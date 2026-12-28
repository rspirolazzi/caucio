from __future__ import annotations

import copy
import uuid
from datetime import timedelta

import pytest

from admin_api.db.base import utcnow
from admin_api.domain.channel_changes import ChannelChange, ChannelChangeStatus
from admin_api.domain.channels import Channel
from admin_api.domain.tenant import TenantStatus
from admin_api.services.channels.changes import resend_abandoned_changes
from admin_api.services.ingestion.reconciliation import (
    reconcile_tenant_ingestion,
    sync_tenant_routes,
)
from admin_api.services.ingestion.source_config import get_source_config
from admin_api.workers.celery_app import celery_app
from tests.helpers import (
    ADMIN_HEADERS,
    active_tenant,
    request_channel,
    run_channel_change,
)

KEPT = "pedidosya"
# In order, with the failure of the services that simulates each one.
ADD = {"n8n_workflow": "n8n_workflow:glovo", "convoy_objects": "convoy_source:glovo"}
REMOVE = {
    "ingress_route": "traefik_delete",
    "convoy_objects": "convoy_delete",
    "n8n_workflow": "n8n_delete",
}


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings):
    return await active_tenant(
        db_session, client, fake_stack, settings, plan_code="pro", channels=["rappi", KEPT]
    )


@pytest.fixture
def run(engine, fake_stack, settings):
    async def _run(change) -> str | None:
        return await run_channel_change(engine, change["id"], fake_stack, settings)

    return _run


async def read(client, tenant, change) -> dict:
    response = await client.get(
        f"/admin/tenants/{tenant.id}/channel-changes", headers=ADMIN_HEADERS
    )
    return next(item for item in response.json()["items"] if item["id"] == change["id"])


async def retry(client, tenant, change) -> None:
    response = await client.post(
        f"/admin/tenants/{tenant.id}/channel-changes/{change['id']}/retry", headers=ADMIN_HEADERS
    )
    assert response.status_code == 202, response.text


async def load_secret(client, tenant, channel: str) -> None:
    response = await client.put(
        f"/admin/tenants/{tenant.id}/channels/{channel}/source-config",
        headers=ADMIN_HEADERS, json={"hmac_secret": f"{channel}-secret"},
    )
    assert response.status_code == 200, response.text


def owned(stack, slug: str, channel: str) -> dict:
    """Everything that a channel has in the services, by name."""
    state, prefix = stack.state, f"{slug}-{channel}-"
    objects = {
        name: value
        for group in (
            state.convoy["endpoints"], state.convoy["sources"], state.convoy["subscriptions"],
            state.n8n["workflows"],
        )
        for name, value in group.items()
        if name.startswith(prefix)
    }
    route = state.traefik_routes.get(f"webhook-{slug}-{channel}")
    return copy.deepcopy(objects | ({"route": route} if route else {}))


def secrets_of(stack, channel: str) -> list[str]:
    return [name for name in stack.state.secrets if name.endswith(f":{channel}")]


async def test_a_new_channel_receives_once_it_has_its_secret(
    client, tenant, db_session, engine, fake_stack, run
) -> None:
    before = owned(fake_stack, tenant.slug, KEPT)
    change = await request_channel(client, tenant, "add", "glovo")
    assert await run(change) == "succeeded"
    done = await read(client, tenant, change)
    assert done["finished_at"] and done["failed_step"] is done["error_code"] is None

    detail = (await client.get(f"/admin/tenants/{tenant.id}", headers=ADMIN_HEADERS)).json()
    glovo = next(item for item in detail["channels"] if item["channel"] == "glovo")
    assert glovo["ingestion_status"] == "pending_credentials"
    assert glovo["webhook_url"].endswith(f"/webhooks/{tenant.slug}/glovo")
    assert len(owned(fake_stack, tenant.slug, "glovo")) == 4  # Without a route.

    await load_secret(client, tenant, "glovo")
    await sync_tenant_routes(db_session, tenant_id=tenant.id, stack=fake_stack)
    assert "route" in owned(fake_stack, tenant.slug, "glovo")
    assert owned(fake_stack, tenant.slug, KEPT) == before
    # A second message for the same change does nothing.
    assert await run(change) == "succeeded"


async def test_nothing_is_left_of_a_removed_channel(
    client, tenant, db_session, fake_stack, settings, run, monkeypatch
) -> None:
    before = owned(fake_stack, tenant.slug, KEPT)
    assert len(owned(fake_stack, tenant.slug, "rappi")) == 5
    assert len(secrets_of(fake_stack, "rappi")) == 2
    order = []
    for owner, name in (
        (fake_stack.traefik, "delete_route"), (fake_stack.convoy, "delete_channel"),
        (fake_stack.n8n, "delete_channel"), (fake_stack.secret_store, "delete"),
    ):
        original = getattr(owner, name)

        async def spy(*args, _original=original, _owner=type(owner).__name__):
            order.append(_owner)
            return await _original(*args)

        monkeypatch.setattr(owner, name, spy)

    change = await request_channel(client, tenant, "remove", "rappi")
    assert await run(change) == "succeeded"
    assert order == ["FakeTraefik", "FakeConvoy", "FakeN8n", "FakeSecretStore", "FakeSecretStore"]
    assert owned(fake_stack, tenant.slug, "rappi") == {}
    assert secrets_of(fake_stack, "rappi") == []
    assert await get_source_config(db_session, tenant.id, Channel.RAPPI) is None
    assert owned(fake_stack, tenant.slug, KEPT) == before
    assert len(secrets_of(fake_stack, KEPT)) == 2

    # The hourly reconciliation does not bring it back.
    await reconcile_tenant_ingestion(
        db_session, tenant_id=tenant.id, stack=fake_stack, settings=settings
    )
    assert owned(fake_stack, tenant.slug, "rappi") == {}


async def test_a_channel_that_returns_is_a_new_one(client, tenant, db_session, run) -> None:
    old = await get_source_config(db_session, tenant.id, Channel.RAPPI)
    tenant_id, url, source_id = tenant.id, old.public_url, old.source_id
    assert await run(await request_channel(client, tenant, "remove", "rappi")) == "succeeded"
    assert await run(await request_channel(client, tenant, "add", "rappi")) == "succeeded"
    db_session.expunge_all()
    new = await get_source_config(db_session, tenant_id, Channel.RAPPI)
    assert new.public_url == url and new.source_id != source_id
    assert (new.status.value, new.hmac_secret_ref, new.configured_at) == (
        "pending_credentials", None, None,
    )


@pytest.mark.parametrize("failed", ADD)
async def test_an_incomplete_add_is_retried_without_duplicates(
    client, tenant, db_session, fake_stack, settings, run, failed
) -> None:
    fake_stack.state.failures.add(ADD[failed])
    change = await request_channel(client, tenant, "add", "glovo")
    assert await run(change) == "incomplete"
    # It may fail again.
    await retry(client, tenant, change)
    assert await run(change) == "incomplete"
    stopped = await read(client, tenant, change)
    assert (stopped["failed_step"], stopped["error_code"]) == (failed, "PROVISIONING_STEP_FAILED")
    assert await get_source_config(db_session, tenant.id, Channel.GLOVO) is None
    half = owned(fake_stack, tenant.slug, "glovo")

    # The reconciliation leaves it alone, and still takes care of the others.
    done = await reconcile_tenant_ingestion(
        db_session, tenant_id=tenant.id, stack=fake_stack, settings=settings
    )
    assert done["channels"] == 2

    fake_stack.state.failures.clear()
    await retry(client, tenant, change)
    assert await run(change) == "succeeded"
    ready = owned(fake_stack, tenant.slug, "glovo")
    assert len(ready) == 4 and half.items() <= ready.items()
    finished = await read(client, tenant, change)
    assert finished["failed_step"] is finished["error_code"] is None


async def test_an_unexpected_error_when_saving(
    client, tenant, db_session, run, monkeypatch
) -> None:
    from admin_api.services.ingestion import reconciliation

    original = reconciliation.ensure_source_config

    async def fail(*_args, **_kwargs):
        raise RuntimeError("secret-in-the-message")

    monkeypatch.setattr(reconciliation, "ensure_source_config", fail)
    change = await request_channel(client, tenant, "add", "glovo")
    assert await run(change) == "incomplete"
    stopped = await read(client, tenant, change)
    assert (stopped["failed_step"], stopped["error_code"]) == ("source_config", "UNEXPECTED_ERROR")
    monkeypatch.setattr(reconciliation, "ensure_source_config", original)
    await retry(client, tenant, change)
    assert await run(change) == "succeeded"


@pytest.mark.parametrize("failed", ADD)
async def test_what_an_add_left_half_done_is_deleted(
    client, tenant, fake_stack, run, failed
) -> None:
    fake_stack.state.failures.add(ADD[failed])
    assert await run(await request_channel(client, tenant, "add", "glovo")) == "incomplete"
    # Nothing has to work again to give up.
    assert await run(await request_channel(client, tenant, "remove", "glovo")) == "succeeded"
    assert owned(fake_stack, tenant.slug, "glovo") == {}
    assert secrets_of(fake_stack, "glovo") == []


@pytest.mark.parametrize("failed", REMOVE)
async def test_a_removal_stops_at_the_first_failure(
    client, tenant, db_session, fake_stack, run, failed
) -> None:
    fake_stack.state.failures.add(REMOVE[failed])
    change = await request_channel(client, tenant, "remove", "rappi")
    assert await run(change) == "incomplete"
    stopped = await read(client, tenant, change)
    assert (stopped["failed_step"], stopped["error_code"]) == (failed, "PROVISIONING_STEP_FAILED")
    assert ("route" in owned(fake_stack, tenant.slug, "rappi")) is (failed == "ingress_route")
    assert len(secrets_of(fake_stack, "rappi")) == 2

    fake_stack.state.failures.clear()
    # Even without a retry, no more orders arrive.
    await sync_tenant_routes(db_session, tenant_id=tenant.id, stack=fake_stack)
    assert "route" not in owned(fake_stack, tenant.slug, "rappi")
    await retry(client, tenant, change)
    assert await run(change) == "succeeded"
    assert owned(fake_stack, tenant.slug, "rappi") == {}
    assert secrets_of(fake_stack, "rappi") == []


async def test_half_removed_channels_do_not_break_the_metrics(
    client, tenant, fake_stack, run
) -> None:
    fake_stack.state.failures.add("n8n_delete")
    assert await run(await request_channel(client, tenant, "remove", "rappi")) == "incomplete"
    response = await client.get(
        f"/admin/tenants/{tenant.id}/webhook-metrics", headers=ADMIN_HEADERS
    )
    assert [item["channel"] for item in response.json()["items"]] == [KEPT]


@pytest.mark.parametrize("action", ["add", "remove"])
async def test_a_tenant_that_is_not_active_is_not_touched(
    client, tenant, db_session, fake_stack, run, action
) -> None:
    channel = "glovo" if action == "add" else "rappi"
    change = await request_channel(client, tenant, action, channel)
    before = owned(fake_stack, tenant.slug, channel)
    tenant.status = TenantStatus.SUSPENDED
    await db_session.commit()
    assert await run(change) == "incomplete"
    stopped = await read(client, tenant, change)
    assert (stopped["failed_step"], stopped["error_code"]) == (None, "TENANT_NOT_ACTIVE")
    assert owned(fake_stack, tenant.slug, channel) == before

    tenant.status = TenantStatus.ACTIVE
    await db_session.commit()
    await retry(client, tenant, change)
    assert await run(change) == "succeeded"


@pytest.mark.parametrize(
    ("status", "age", "resent"),
    [
        ("queued", 3, True), ("running", 3, True), ("queued", 1, False), ("running", 1, False),
        ("incomplete", 3, False), ("succeeded", 3, False), ("cancelled", 3, False),
    ],
)
async def test_the_abandoned_changes_are_sent_again(
    client, tenant, db_session, run, status, age, resent
) -> None:
    accepted = await request_channel(client, tenant, "add", "glovo")
    change_id = uuid.UUID(accepted["id"])
    change = await db_session.get(ChannelChange, change_id)
    change.status = ChannelChangeStatus(status)
    change.updated_at = utcnow() - timedelta(minutes=age)
    await db_session.commit()

    def down(_change_id) -> None:
        raise ConnectionError

    if resent:
        with pytest.raises(ConnectionError):
            await resend_abandoned_changes(db_session, enqueue=down)
        await db_session.rollback()
    sent: list[uuid.UUID] = []
    expected = [change_id] if resent else []
    assert await resend_abandoned_changes(db_session, enqueue=sent.append) == expected
    # The next run gives time to the message that was just sent.
    assert await resend_abandoned_changes(db_session, enqueue=sent.append) == []
    assert sent == expected
    if resent:
        # Also the one whose worker died while it was running.
        assert await run(accepted) == "succeeded"


def test_the_recovery_is_scheduled() -> None:
    entry = celery_app.conf.beat_schedule["recover-channel-changes"]
    for name in (entry["task"], "admin_api.run_channel_change"):
        assert name in celery_app.tasks
        assert celery_app.conf.task_routes[name] == {"queue": "licensing"}
    assert entry["options"]["expires"] < entry["schedule"]
