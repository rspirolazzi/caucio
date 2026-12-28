from __future__ import annotations

import copy

import pytest
from sqlalchemy import select

from admin_api.domain.licensing import LicenseAuditLog, LicenseOperationStatus
from admin_api.domain.notifications import NotificationTenant
from admin_api.domain.tenant import TenantChannel, TenantStatus
from admin_api.services.ingestion.source_config import get_source_config
from tests.helpers import (
    ADMIN_HEADERS,
    active_tenant,
    request_channel,
    run_channel_change,
    run_license_operation,
)

CHANNELS = ["rappi", "pedidosya"]
STEPS = {
    "keygate_license": "keygate_suspend",
    "ingress_routes": "traefik_delete",
    "convoy_endpoints": "convoy_pause",
    "n8n_workflows": "n8n_deactivate",
    "medusa_access": "medusa_access",
}


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings):
    return await active_tenant(
        db_session, client, fake_stack, settings, channels=CHANNELS
    )


async def accept(client, tenant) -> str:
    response = await client.post(
        f"/admin/tenants/{tenant.id}/suspend", headers=ADMIN_HEADERS, json={"reason": "Impago"}
    )
    assert response.status_code == 202, response.text
    return response.json()["operation_id"]


async def read(client, tenant, operation_id) -> dict:
    response = await client.get(
        f"/admin/tenants/{tenant.id}/license-operations/{operation_id}", headers=ADMIN_HEADERS
    )
    return {step["step_key"]: step for step in response.json()["steps"]}


def cuts(state, slug: str) -> dict[str, bool]:
    """Which services are cut for a tenant with the two channels."""
    return {
        "ingress_routes": slug not in state.tracking_routes
        and not [r for r in state.traefik_routes.values() if r["tenant_slug"] == slug],
        "convoy_endpoints": len(state.paused_endpoints) == len(CHANNELS),
        "n8n_workflows": len(state.inactive_workflows) == len(CHANNELS),
        "medusa_access": len(state.suspended_instances) == 1,
        "keygate_license": [i["status"] for i in state.licenses.values()].count("suspended") == 1,
    }


async def test_everything_is_cut_in_order_and_nothing_is_lost(
    client, tenant, db_session, engine, fake_stack, monkeypatch
) -> None:
    state = fake_stack.state
    kept = copy.deepcopy((state.convoy["endpoints"], state.n8n, state.medusa_users,
                          state.containers, state.secrets))
    order: list[str] = []
    for owner, name in (
        (fake_stack.keygate, "suspend_license"), (fake_stack.traefik, "delete_route"),
        (fake_stack.convoy, "pause_endpoint"), (fake_stack.n8n, "deactivate_workflow"),
        (fake_stack.medusa, "set_suspended"),
    ):
        original = getattr(owner, name)

        async def spy(*args, _original=original, _name=name, **kwargs):
            if _name not in order:
                order.append(_name)
            return await _original(*args, **kwargs)

        monkeypatch.setattr(owner, name, spy)

    operation_id = await accept(client, tenant)
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.SUSPENDING
    # The notifications stop when it is accepted, before any step.
    registration = await db_session.get(NotificationTenant, tenant.id, populate_existing=True)
    assert registration.suspended_at is not None and not any(cuts(state, tenant.slug).values())

    status = await run_license_operation(engine, operation_id, fake_stack)
    assert status == LicenseOperationStatus.SUCCEEDED
    assert order == ["suspend_license", "delete_route", "pause_endpoint", "deactivate_workflow",
                     "set_suspended"]
    assert all(cuts(state, tenant.slug).values())
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.SUSPENDED
    assert kept == (state.convoy["endpoints"], state.n8n, state.medusa_users,
                    state.containers, state.secrets)
    for channel in await db_session.scalars(
        select(TenantChannel).where(TenantChannel.tenant_id == tenant.id)
    ):
        config = await get_source_config(db_session, tenant.id, channel.channel)
        assert config.status.value == "configured" and config.hmac_secret_ref
    entries = await db_session.scalars(
        select(LicenseAuditLog).order_by(LicenseAuditLog.occurred_at)
    )
    assert [(item.action.value, item.outcome.value) for item in entries] == [
        ("issue", "succeeded"), ("suspend", "requested"), ("suspend", "succeeded"),
    ]


@pytest.mark.parametrize("failed", STEPS)
async def test_the_other_cuts_are_applied_if_one_fails(
    client, tenant, db_session, engine, fake_stack, failed
) -> None:
    fake_stack.state.failures.add(STEPS[failed])
    operation_id = await accept(client, tenant)
    status = await run_license_operation(engine, operation_id, fake_stack)
    assert status == LicenseOperationStatus.INCOMPLETE
    assert {key for key, done in cuts(fake_stack.state, tenant.slug).items() if not done} == {failed}
    steps = await read(client, tenant, operation_id)
    assert [key for key, step in steps.items() if step["status"] != "succeeded"] == [failed]
    assert steps[failed]["error_code"] == "PROVISIONING_STEP_FAILED"
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.SUSPENDING
    entry = await db_session.scalar(
        select(LicenseAuditLog).where(LicenseAuditLog.outcome == "incomplete")
    )
    assert entry.details == {"failed_steps": [failed]}

    # A second message of the queue does not run it again.
    fake_stack.state.failures.clear()
    await run_license_operation(engine, operation_id, fake_stack)
    assert (await read(client, tenant, operation_id))[failed]["attempts"] == 1


async def test_one_failed_channel_does_not_leave_the_others_open(
    client, tenant, engine, fake_stack, monkeypatch
) -> None:
    original = fake_stack.convoy.pause_endpoint
    calls: list[str] = []

    async def pause(project, endpoint_id):
        calls.append(endpoint_id)
        if len(calls) == 1:
            raise RuntimeError("secret detail of the service")
        await original(project, endpoint_id)

    monkeypatch.setattr(fake_stack.convoy, "pause_endpoint", pause)
    operation_id = await accept(client, tenant)
    await run_license_operation(engine, operation_id, fake_stack)
    assert len(calls) == 2 and fake_stack.state.paused_endpoints == {calls[1]}
    step = (await read(client, tenant, operation_id))["convoy_endpoints"]
    assert (step["status"], step["error_code"]) == ("failed", "UNEXPECTED_ERROR")


async def test_another_tenant_is_not_touched(
    client, tenant, db_session, engine, fake_stack, settings
) -> None:
    other = await active_tenant(
        db_session, client, fake_stack, settings, name="Otro Comercio", channels=["rappi"]
    )
    config = await get_source_config(db_session, other.id, other.channels[0].channel)
    await run_license_operation(engine, await accept(client, tenant), fake_stack)
    state = fake_stack.state
    await db_session.refresh(other)
    assert other.status == TenantStatus.ACTIVE
    assert [r["tenant_slug"] for r in state.traefik_routes.values()] == [other.slug]
    assert list(state.tracking_routes) == [other.slug]
    assert config.endpoint_id not in state.paused_endpoints
    assert config.n8n_workflow_id not in state.inactive_workflows
    assert all(cuts(state, tenant.slug).values())
    registration = await db_session.get(NotificationTenant, other.id)
    assert registration.suspended_at is None


async def test_a_revoked_license_counts_as_done(client, tenant, engine, fake_stack) -> None:
    [license_data] = fake_stack.state.licenses.values()
    license_data["status"] = "revoked"
    status = await run_license_operation(engine, await accept(client, tenant), fake_stack)
    assert status == LicenseOperationStatus.SUCCEEDED and license_data["status"] == "revoked"


async def test_a_worker_that_died_continues_with_the_pending_steps(
    client, tenant, engine, fake_stack, monkeypatch
) -> None:
    operation_id = await accept(client, tenant)

    async def die(*_args, **_kwargs):
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(fake_stack.n8n, "deactivate_workflow", die)
        with pytest.raises(SystemExit):
            await run_license_operation(engine, operation_id, fake_stack)
    status = await run_license_operation(engine, operation_id, fake_stack)
    assert status == LicenseOperationStatus.SUCCEEDED
    steps = await read(client, tenant, operation_id)
    assert {step["attempts"] for step in steps.values()} == {1}


async def test_a_tenant_without_notifications_can_be_suspended(
    client, tenant, db_session, engine, fake_stack
) -> None:
    await db_session.delete(await db_session.get(NotificationTenant, tenant.id))
    await db_session.commit()
    status = await run_license_operation(engine, await accept(client, tenant), fake_stack)
    assert status == LicenseOperationStatus.SUCCEEDED


async def test_a_channel_half_removed_does_not_stop_the_suspension(
    client, db_session, engine, fake_stack, settings
) -> None:
    tenant = await active_tenant(
        db_session, client, fake_stack, settings, plan_code="pro", channels=[*CHANNELS, "glovo"]
    )
    # Its route is still there, and its endpoint is not.
    change = await request_channel(client, tenant, "remove", "glovo")
    fake_stack.state.failures.add("n8n_delete")
    assert await run_channel_change(engine, change["id"], fake_stack, settings) == "incomplete"
    fake_stack.state.traefik_routes[f"webhook-{tenant.slug}-glovo"] = {"tenant_slug": tenant.slug}

    status = await run_license_operation(engine, await accept(client, tenant), fake_stack)
    assert status == LicenseOperationStatus.SUCCEEDED
    assert all(cuts(fake_stack.state, tenant.slug).values())
