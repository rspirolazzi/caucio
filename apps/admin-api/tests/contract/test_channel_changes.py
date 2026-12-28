from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from admin_api.api.v1 import admin_channels
from admin_api.db.base import utcnow
from admin_api.domain.activity import OperatorActivity
from admin_api.domain.channel_changes import ChannelChange, ChannelChangeStatus
from admin_api.domain.channels import Channel
from admin_api.domain.licensing import LicenseAction, LicenseOperation, LicenseOperationStatus
from admin_api.domain.tenant import TenantChannel, TenantStatus
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.ingestion.source_config import get_source_config
from tests.helpers import (
    ADMIN_HEADERS,
    active_tenant,
    request_channel,
    run_channel_change,
)


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings):
    """With room for 3 more channels."""
    return await active_tenant(
        db_session, client, fake_stack, settings, plan_code="pro", channels=["rappi", "pedidosya"]
    )


async def listed(client, tenant) -> list[dict]:
    response = await client.get(
        f"/admin/tenants/{tenant.id}/channel-changes", headers=ADMIN_HEADERS
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def channels(client, tenant) -> dict[str, dict]:
    response = await client.get(f"/admin/tenants/{tenant.id}", headers=ADMIN_HEADERS)
    return {item["channel"]: item for item in response.json()["channels"]}


async def set_status(db_session, change, status: str) -> None:
    row = await db_session.get(ChannelChange, uuid.UUID(change["id"]), populate_existing=True)
    row.status = ChannelChangeStatus(status)
    await db_session.commit()


async def retry(client, tenant, change_id):
    return await client.post(
        f"/admin/tenants/{tenant.id}/channel-changes/{change_id}/retry", headers=ADMIN_HEADERS
    )


async def test_add(client, tenant, db_session, enqueue_calls) -> None:
    change = await request_channel(client, tenant, "add", "glovo")
    assert (change["action"], change["channel"], change["status"]) == ("add", "glovo", "queued")
    assert change["failed_step"] is change["error_code"] is change["finished_at"] is None
    assert ("channel", change["id"]) in enqueue_calls
    assert [item["id"] for item in await listed(client, tenant)] == [change["id"]]
    # It is already one of the channels, and it is being prepared.
    glovo = (await channels(client, tenant))["glovo"]
    assert glovo["ingestion_status"] is None and glovo["webhook_url"] is None
    # The body has the channel, not the path.
    entry = await db_session.scalar(
        select(OperatorActivity).where(OperatorActivity.reference_id == uuid.UUID(change["id"]))
    )
    assert (entry.target_type.value, entry.target_id) == ("channel", "glovo")
    assert (entry.reference_type.value, entry.outcome.value) == ("channel_change", "accepted")


async def test_remove(client, tenant, db_session, enqueue_calls) -> None:
    change = await request_channel(client, tenant, "remove", "rappi")
    assert (change["action"], change["status"]) == ("remove", "queued")
    assert ("channel", change["id"]) in enqueue_calls
    assert set(await channels(client, tenant)) == {"pedidosya"}
    config = await get_source_config(db_session, tenant.id, Channel.RAPPI)
    await db_session.refresh(config)
    assert config.status.value == "disabled"


@pytest.mark.parametrize(
    ("status", "operation", "code"),
    [
        ("suspended", None, "TENANT_SUSPENDED"),
        ("suspending", "running", "LICENSE_OPERATION_IN_PROGRESS"),
        ("reactivating", "incomplete", "LICENSE_OPERATION_INCOMPLETE"),
        ("provisioning", None, "INVALID_TENANT_STATUS"),
        ("provisioning_failed", None, "INVALID_TENANT_STATUS"),
    ],
)
async def test_only_active_tenants(client, tenant, db_session, status, operation, code) -> None:
    incomplete = await request_channel(client, tenant, "add", "glovo")
    await set_status(db_session, incomplete, "incomplete")
    tenant.status = TenantStatus(status)
    if operation:
        db_session.add(
            LicenseOperation(
                tenant_id=tenant.id,
                action=LicenseAction.SUSPEND,
                status=LicenseOperationStatus(operation),
                reason="Impago",
                requested_by="other",
                last_requested_by="other",
            )
        )
    await db_session.commit()
    for action, channel in (("add", "cabify"), ("remove", "rappi")):
        body = await request_channel(client, tenant, action, channel, status=409)
        assert body["code"] == code
    response = await retry(client, tenant, incomplete["id"])
    assert (response.status_code, response.json()["code"]) == (409, code)
    assert len(await listed(client, tenant)) == 1


@pytest.mark.parametrize("action", ["add", "remove"])
@pytest.mark.parametrize("status", ["queued", "running", "incomplete"])
async def test_repeating_a_request_returns_the_same_change(
    client, tenant, db_session, enqueue_calls, action, status
) -> None:
    channel = "glovo" if action == "add" else "rappi"
    change = await request_channel(client, tenant, action, channel)
    await set_status(db_session, change, status)
    enqueue_calls.clear()
    again = await request_channel(client, tenant, action, channel)
    assert (again["id"], again["status"]) == (change["id"], status)
    # A message that was lost is sent again. An incomplete one waits for a retry.
    assert enqueue_calls == ([("channel", change["id"])] if status == "queued" else [])


@pytest.mark.parametrize("status", ["queued", "running"])
async def test_an_add_in_progress_cannot_be_removed(client, tenant, db_session, status) -> None:
    change = await request_channel(client, tenant, "add", "glovo")
    await set_status(db_session, change, status)
    body = await request_channel(client, tenant, "remove", "glovo", status=409)
    assert body["code"] == "CHANNEL_CHANGE_UNFINISHED"


@pytest.mark.parametrize("status", ["queued", "running", "incomplete"])
async def test_a_channel_cannot_return_until_it_is_removed(
    client, tenant, db_session, status
) -> None:
    change = await request_channel(client, tenant, "remove", "rappi")
    await set_status(db_session, change, status)
    body = await request_channel(client, tenant, "add", "rappi", status=409)
    assert body["code"] == "CHANNEL_CHANGE_UNFINISHED"


async def test_removing_an_incomplete_add_cancels_it(client, tenant, db_session) -> None:
    added = await request_channel(client, tenant, "add", "glovo")
    await set_status(db_session, added, "incomplete")
    removed = await request_channel(client, tenant, "remove", "glovo")
    changes = {item["id"]: item for item in await listed(client, tenant)}
    assert changes[added["id"]]["status"] == "cancelled"
    assert changes[added["id"]]["finished_at"] is not None
    assert changes[removed["id"]]["status"] == "queued"
    assert "glovo" not in await channels(client, tenant)


async def test_rejections(client, tenant, db_session) -> None:
    async def code(action: str, channel: str, status: int) -> str:
        return (await request_channel(client, tenant, action, channel, status=status))["code"]

    assert await code("add", "rappi", 409) == "CHANNEL_ALREADY_ADDED"
    assert await code("remove", "cabify", 404) == "CHANNEL_NOT_SELECTED"
    await request_channel(client, tenant, "remove", "rappi")
    assert await code("remove", "pedidosya", 409) == "LAST_CHANNEL"
    response = await client.post(
        f"/admin/tenants/{tenant.id}/channels", headers=ADMIN_HEADERS, json={"channel": "other"}
    )
    assert response.status_code == 422
    entries = (await db_session.scalars(
        select(OperatorActivity).where(OperatorActivity.outcome == "rejected")
    )).all()
    assert {(entry.error_code, entry.target_id) for entry in entries} >= {
        ("CHANNEL_ALREADY_ADDED", "rappi"),
        ("CHANNEL_NOT_SELECTED", "cabify"),
        ("LAST_CHANNEL", "pedidosya"),
    }


async def test_the_limit_of_the_plan(client, db_session, fake_stack, settings) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    await request_channel(client, tenant, "add", "glovo")
    # The first one is not ready yet, and it already counts.
    body = await request_channel(client, tenant, "add", "cabify", status=409)
    assert body["code"] == "PLAN_SOURCE_LIMIT_EXCEEDED"
    assert body["errors"] == [{"limit": 2, "requested": 3, "excess": 1}]
    # A disabled channel leaves its place, as when enabling another one.
    path = f"/admin/tenants/{tenant.id}/channels/rappi/source-config/disable"
    assert (await client.post(path, headers=ADMIN_HEADERS)).status_code == 200
    await request_channel(client, tenant, "add", "cabify")


async def test_missing_tenant_or_change(client, tenant) -> None:
    base = f"/admin/tenants/{uuid.uuid4()}"
    for response in (
        await client.get(f"{base}/channel-changes", headers=ADMIN_HEADERS),
        await client.get(f"{base}/channels/rappi/removal-impact", headers=ADMIN_HEADERS),
        await client.delete(f"{base}/channels/rappi", headers=ADMIN_HEADERS),
        await client.post(f"{base}/channels", headers=ADMIN_HEADERS, json={"channel": "rappi"}),
    ):
        assert (response.status_code, response.json()["code"]) == (404, "TENANT_NOT_FOUND")
    response = await retry(client, tenant, uuid.uuid4())
    assert (response.status_code, response.json()["code"]) == (404, "CHANNEL_CHANGE_NOT_FOUND")


async def test_the_change_of_another_tenant_is_not_found(
    client, tenant, db_session, fake_stack, settings
) -> None:
    other = await active_tenant(db_session, client, fake_stack, settings, name="Otro Comercio")
    change = await request_channel(client, other, "add", "glovo")
    await set_status(db_session, change, "incomplete")
    response = await retry(client, tenant, change["id"])
    assert (response.status_code, response.json()["code"]) == (404, "CHANNEL_CHANGE_NOT_FOUND")


async def test_retry(client, tenant, db_session, enqueue_calls) -> None:
    change = await request_channel(client, tenant, "add", "glovo")
    for status in ("queued", "running", "succeeded", "cancelled"):
        await set_status(db_session, change, status)
        response = await retry(client, tenant, change["id"])
        assert (response.status_code, response.json()["code"]) == (
            409, "CHANNEL_CHANGE_NOT_RETRYABLE",
        )
    await set_status(db_session, change, "incomplete")
    enqueue_calls.clear()
    response = await retry(client, tenant, change["id"])
    assert (response.status_code, response.json()["status"]) == (202, "queued")
    assert enqueue_calls == [("channel", change["id"])]


async def test_the_queue_is_down(client, tenant, monkeypatch) -> None:
    def down(_change_id) -> None:
        raise ConnectionError

    monkeypatch.setattr(admin_channels, "enqueue_channel_change", down)
    body = await request_channel(client, tenant, "add", "glovo", status=503)
    assert body["code"] == "SERVICE_UNAVAILABLE"
    # It was accepted: the periodic task will send it.
    assert [item["status"] for item in await listed(client, tenant)] == ["queued"]


async def test_the_unfinished_changes_are_always_listed(client, tenant, db_session) -> None:
    oldest = await request_channel(client, tenant, "add", "glovo")
    db_session.add_all(
        ChannelChange(
            tenant_id=tenant.id, channel=Channel.CABIFY, action="add",
            status=ChannelChangeStatus.SUCCEEDED, requested_by="x", last_requested_by="x",
            created_at=utcnow() + timedelta(seconds=second),
        )
        for second in range(1, 61)
    )
    await db_session.commit()
    items = await listed(client, tenant)
    assert len(items) == 50 and items[-1]["id"] == oldest["id"]


async def test_pending_deliveries(client, tenant, db_session, fake_stack, monkeypatch) -> None:
    path = f"/admin/tenants/{tenant.id}/channels"
    config = await get_source_config(db_session, tenant.id, Channel.RAPPI)
    other = await get_source_config(db_session, tenant.id, Channel.PEDIDOSYA)
    fake_stack.state.convoy["event_deliveries"] += [
        {"endpoint_id": config.endpoint_id, "status": status}
        for status in ("Scheduled", "Processing", "Retry", "Success", "Failure", "Discarded")
    ] + [{"endpoint_id": other.endpoint_id, "status": "Scheduled"}]

    async def pending(channel: str):
        response = await client.get(f"{path}/{channel}/removal-impact", headers=ADMIN_HEADERS)
        assert response.status_code == 200, response.text
        return response.json()["pending_deliveries"]

    assert (await pending("rappi"), await pending("pedidosya")) == (3, 1)
    # Without its resources, nothing could arrive.
    await request_channel(client, tenant, "add", "glovo")
    assert await pending("glovo") == 0
    missing = await client.get(f"{path}/cabify/removal-impact", headers=ADMIN_HEADERS)
    assert (missing.status_code, missing.json()["code"]) == (404, "CHANNEL_NOT_SELECTED")

    async def down(*_args, **_kwargs):
        raise IntegrationError("CONVOY_UNAVAILABLE", "Convoy is unreachable", transient=True)

    monkeypatch.setattr(fake_stack.convoy, "list_event_deliveries", down)
    assert await pending("rappi") is None


async def test_the_template_version_is_shown(client, tenant, engine, fake_stack, settings) -> None:
    change = await request_channel(client, tenant, "add", "glovo")
    await run_channel_change(engine, change["id"], fake_stack, settings)
    versions = {key: item["template_version"] for key, item in (await channels(client, tenant)).items()}
    assert versions == {"rappi": "fake-v1", "pedidosya": "fake-v1", "glovo": "fake-v1"}


async def test_the_row_of_the_channel_exists_once(client, tenant, db_session) -> None:
    await request_channel(client, tenant, "add", "glovo")
    await request_channel(client, tenant, "add", "glovo")
    rows = await db_session.scalars(
        select(TenantChannel.channel).where(TenantChannel.tenant_id == tenant.id)
    )
    assert sorted(rows) == ["glovo", "pedidosya", "rappi"]
