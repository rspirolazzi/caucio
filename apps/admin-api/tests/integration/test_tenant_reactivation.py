from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from admin_api.domain.channels import Channel
from admin_api.domain.licensing import LicenseAuditLog, LicenseOperationStatus
from admin_api.domain.notifications import NotificationTenant
from admin_api.domain.tenant import TenantStatus
from admin_api.integrations.protocols import HealthResult
from admin_api.services.ingestion.source_config import get_source_config
from admin_api.services.notifications.ingestion_failures import report_ingestion_failures
from tests.helpers import (
    ADMIN_HEADERS,
    active_tenant,
    request_channel,
    run_channel_change,
    run_license_operation,
)
from tests.integration.test_tenant_suspension import CHANNELS, accept, cuts, read

# In the order of the reactivation, with the failure that each one simulates.
STEPS = {
    "medusa_access": "medusa_access",
    "n8n_workflows": "n8n_activate",
    "convoy_endpoints": "convoy_activate",
    "ingress_routes": "traefik_route",
    "keygate_license": "keygate_reinstate",
    "health_check": "health_check",
}


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings):
    return await active_tenant(db_session, client, fake_stack, settings, channels=CHANNELS)


async def suspend(client, tenant, engine, stack) -> None:
    status = await run_license_operation(engine, await accept(client, tenant), stack)
    assert status == LicenseOperationStatus.SUCCEEDED


async def accept_reactivation(client, tenant) -> str:
    response = await client.post(
        f"/admin/tenants/{tenant.id}/reactivate", headers=ADMIN_HEADERS
    )
    assert response.status_code == 202, response.text
    return response.json()["operation_id"]


def configuration(state):
    return copy.deepcopy((
        state.traefik_routes, state.tracking_routes, state.convoy, state.n8n, state.medusa_users,
        state.containers, state.secrets, state.licenses, state.paused_endpoints,
        state.inactive_workflows, state.suspended_instances,
    ))


async def test_everything_returns_in_reverse_order(
    client, tenant, db_session, engine, fake_stack, monkeypatch
) -> None:
    before = configuration(fake_stack.state)
    await suspend(client, tenant, engine, fake_stack)
    assert configuration(fake_stack.state) != before
    order: list[str] = []
    for owner, name in (
        (fake_stack.keygate, "reinstate_license"), (fake_stack.traefik, "upsert_route"),
        (fake_stack.traefik, "upsert_tracking_route"), (fake_stack.convoy, "activate_endpoint"),
        (fake_stack.n8n, "activate_workflow"), (fake_stack.medusa, "set_suspended"),
        (fake_stack.health_probe, "check_all"),
    ):
        original = getattr(owner, name)

        async def spy(*args, _original=original, _name=name, **kwargs):
            if _name not in order:
                order.append(_name)
            return await _original(*args, **kwargs)

        monkeypatch.setattr(owner, name, spy)

    operation_id = await accept_reactivation(client, tenant)
    registration = await db_session.get(NotificationTenant, tenant.id, populate_existing=True)
    assert registration.suspended_at is not None and order == []

    status = await run_license_operation(engine, operation_id, fake_stack)
    assert status == LicenseOperationStatus.SUCCEEDED
    assert order == ["set_suspended", "activate_workflow", "activate_endpoint", "upsert_route",
                     "upsert_tracking_route", "reinstate_license", "check_all"]
    # Same configuration as before the suspension, without loading anything again.
    assert configuration(fake_stack.state) == before
    await db_session.refresh(tenant)
    await db_session.refresh(registration)
    assert tenant.status == TenantStatus.ACTIVE
    assert registration.suspended_at is None and registration.reactivated_at is not None
    entries = await db_session.scalars(
        select(LicenseAuditLog).order_by(LicenseAuditLog.occurred_at)
    )
    assert [(item.action.value, item.outcome.value) for item in entries] == [
        ("issue", "succeeded"),
        ("suspend", "requested"), ("suspend", "succeeded"),
        ("reactivate", "requested"), ("reactivate", "succeeded"),
    ]

    # The cycle can be repeated.
    await suspend(client, tenant, engine, fake_stack)
    assert all(cuts(fake_stack.state, tenant.slug).values())


@pytest.mark.parametrize("failed", STEPS)
async def test_it_stops_at_the_first_failure(
    client, tenant, db_session, engine, fake_stack, failed
) -> None:
    await suspend(client, tenant, engine, fake_stack)
    operation_id = await accept_reactivation(client, tenant)
    fake_stack.state.failures.add(STEPS[failed])
    status = await run_license_operation(engine, operation_id, fake_stack)
    assert status == LicenseOperationStatus.INCOMPLETE

    position = list(STEPS).index(failed)
    steps = await read(client, tenant, operation_id)
    assert [step["status"] for step in steps.values()] == (
        ["succeeded"] * position + ["failed"] + ["pending"] * (len(STEPS) - position - 1)
    )
    still_cut = {key for key, done in cuts(fake_stack.state, tenant.slug).items() if done}
    assert still_cut == set(list(STEPS)[position:]) - {"health_check"}
    await db_session.refresh(tenant)
    registration = await db_session.get(NotificationTenant, tenant.id, populate_existing=True)
    assert tenant.status == TenantStatus.REACTIVATING and registration.suspended_at is not None
    entry = await db_session.scalar(
        select(LicenseAuditLog).where(LicenseAuditLog.outcome == "incomplete")
    )
    assert entry.details == {"failed_steps": [failed]}


async def test_an_unhealthy_component_prevents_the_activation(
    client, tenant, db_session, engine, fake_stack, monkeypatch
) -> None:
    await suspend(client, tenant, engine, fake_stack)

    async def check_all(_ctx, _medusa):
        return [HealthResult("keygate", True), HealthResult("n8n", False)]

    monkeypatch.setattr(fake_stack.health_probe, "check_all", check_all)
    operation_id = await accept_reactivation(client, tenant)
    await run_license_operation(engine, operation_id, fake_stack)
    step = (await read(client, tenant, operation_id))["health_check"]
    assert (step["status"], step["error_code"]) == ("failed", "N8N_UNHEALTHY")
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.REACTIVATING


async def test_a_disabled_channel_stays_disabled(
    client, tenant, db_session, engine, fake_stack
) -> None:
    response = await client.post(
        f"/admin/tenants/{tenant.id}/channels/pedidosya/source-config/disable",
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 200
    await suspend(client, tenant, engine, fake_stack)
    await run_license_operation(engine, await accept_reactivation(client, tenant), fake_stack)
    routes = fake_stack.state.traefik_routes.values()
    assert [route["channel"] for route in routes] == ["rappi"]
    statuses = {}
    for channel in CHANNELS:
        config = await get_source_config(db_session, tenant.id, Channel(channel))
        await db_session.refresh(config)
        statuses[channel] = config.status.value
    assert statuses == {"rappi": "configured", "pedidosya": "disabled"}


async def test_another_tenant_stays_suspended(
    client, tenant, db_session, engine, fake_stack, settings
) -> None:
    other = await active_tenant(
        db_session, client, fake_stack, settings, name="Otro Comercio", channels=["rappi"]
    )
    config = await get_source_config(db_session, other.id, Channel.RAPPI)
    for item in (tenant, other):
        await suspend(client, item, engine, fake_stack)
    await run_license_operation(engine, await accept_reactivation(client, tenant), fake_stack)
    state = fake_stack.state
    await db_session.refresh(other)
    assert other.status == TenantStatus.SUSPENDED
    assert state.paused_endpoints == {config.endpoint_id}
    assert state.inactive_workflows == {config.n8n_workflow_id}
    assert list(state.tracking_routes) == [tenant.slug] and len(state.suspended_instances) == 1


async def test_a_license_revoked_after_the_request(client, tenant, engine, fake_stack) -> None:
    await suspend(client, tenant, engine, fake_stack)
    operation_id = await accept_reactivation(client, tenant)
    [license_data] = fake_stack.state.licenses.values()
    license_data["status"] = "revoked"
    status = await run_license_operation(engine, operation_id, fake_stack)
    assert status == LicenseOperationStatus.INCOMPLETE
    step = (await read(client, tenant, operation_id))["keygate_license"]
    assert step["error_code"] == "KEYGATE_LICENSE_REVOKED"


async def test_a_tenant_without_notifications(
    client, tenant, db_session, engine, fake_stack
) -> None:
    await db_session.delete(await db_session.get(NotificationTenant, tenant.id))
    await db_session.commit()
    await suspend(client, tenant, engine, fake_stack)
    status = await run_license_operation(
        engine, await accept_reactivation(client, tenant), fake_stack
    )
    assert status == LicenseOperationStatus.SUCCEEDED
    # Without notifications there is no tracking page to publish.
    assert fake_stack.state.tracking_routes == {}


async def test_failures_during_the_suspension_are_not_reported(
    client, tenant, db_session, engine, fake_stack
) -> None:
    config = await get_source_config(db_session, tenant.id, Channel.RAPPI)
    await suspend(client, tenant, engine, fake_stack)
    failure = {"status": "Failure", "source_id": config.source_id,
               "endpoint_id": config.endpoint_id}
    during = datetime.now(UTC).isoformat()
    deliveries = fake_stack.state.convoy["event_deliveries"]
    deliveries.append({**failure, "id": "during", "created_at": during, "updated_at": during})
    await run_license_operation(engine, await accept_reactivation(client, tenant), fake_stack)
    summary = await report_ingestion_failures(db_session, stack=fake_stack)
    assert summary == {"reported": 0, "failed": 0}

    later = (datetime.now(UTC) + timedelta(seconds=1)).isoformat()
    deliveries.append({**failure, "id": "later", "created_at": later, "updated_at": later})
    assert (await report_ingestion_failures(db_session, stack=fake_stack))["reported"] == 1
    [reported] = fake_stack.state.medusa_ingestion_failures[str(tenant.id)]
    assert reported["count"] == 1


async def test_a_channel_half_removed_does_not_stop_the_reactivation(
    client, db_session, engine, fake_stack, settings
) -> None:
    tenant = await active_tenant(
        db_session, client, fake_stack, settings, plan_code="pro", channels=[*CHANNELS, "glovo"]
    )
    change = await request_channel(client, tenant, "remove", "glovo")
    fake_stack.state.failures.add("n8n_delete")
    assert await run_channel_change(engine, change["id"], fake_stack, settings) == "incomplete"
    await suspend(client, tenant, engine, fake_stack)

    operation_id = await accept_reactivation(client, tenant)
    status = await run_license_operation(engine, operation_id, fake_stack)
    assert status == LicenseOperationStatus.SUCCEEDED
    routes = {route["channel"] for route in fake_stack.state.traefik_routes.values()}
    assert routes == set(CHANNELS)

    # The removal continues where it was.
    fake_stack.state.failures.clear()
    response = await client.post(
        f"/admin/tenants/{tenant.id}/channel-changes/{change['id']}/retry", headers=ADMIN_HEADERS
    )
    assert response.status_code == 202, response.text
    assert await run_channel_change(engine, change["id"], fake_stack, settings) == "succeeded"
