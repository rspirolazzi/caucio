"""The operations of the admin panel that connect a channel to its real account."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from admin_api.api.v1 import admin_channels
from admin_api.domain.activity import OperatorActivity
from admin_api.domain.channels import Channel
from admin_api.domain.connections import ChannelConnection
from admin_api.services.connections.credentials import get_connection
from tests.channel_fakes import SECRET, WEBHOOK_SECRET, FakeChannels, connection_body
from tests.helpers import ADMIN_HEADERS, active_tenant, request_channel, run_channel_change


@pytest.fixture
def channels(monkeypatch) -> FakeChannels:
    return FakeChannels().install(monkeypatch)


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings, channels):
    return await active_tenant(
        db_session, client, fake_stack, settings, channels=["rappi", "pedidosya"]
    )


def url(tenant, channel: str = "rappi", more: str = "") -> str:
    return f"/admin/tenants/{tenant.id}/channels/{channel}/connection{more}"


async def ask(client, method: str, address: str, expected: int | tuple[int, str], **options):
    response = await client.request(method, address, headers=ADMIN_HEADERS, **options)
    body = response.json()
    got = (response.status_code, body.get("code")) if isinstance(expected, tuple) else (
        response.status_code
    )
    assert got == expected, response.text
    assert SECRET not in response.text and WEBHOOK_SECRET not in response.text
    assert "the-client" not in response.text
    return body


@pytest.fixture
def connect(client, engine, fake_stack, settings):
    async def _connect(tenant, channel: str = "rappi", **changes) -> dict:
        body = connection_body(channel, **changes)
        change = await ask(client, "PUT", url(tenant, channel), 202, json=body)
        status = await run_channel_change(engine, change["id"], fake_stack, settings)
        assert status == "succeeded"
        return await ask(client, "GET", url(tenant, channel), 200)

    return _connect


async def test_what_is_seen_before_and_after(client, tenant, connect, enqueue_calls) -> None:
    before = await ask(client, "GET", url(tenant, "pedidosya"), 200)
    assert before["webhook_url"].endswith(f"/webhooks/{tenant.slug}/pedidosya")
    assert before["status"] is before["store_id"] is before["change"] is None
    assert "AR" in before["countries"] and "BR" not in before["countries"]

    body = connection_body("pedidosya")
    change = await ask(client, "PUT", url(tenant, "pedidosya"), 202, json=body)
    assert (change["action"], change["status"]) == ("connect", "queued")
    assert ("channel", change["id"]) in enqueue_calls
    during = await ask(client, "GET", url(tenant, "pedidosya"), 200)
    assert (during["status"], during["change"]["id"]) == ("connecting", change["id"])


async def test_a_connected_channel(client, tenant, connect) -> None:
    for channel, chain in (("rappi", None), ("pedidosya", "chain-1")):
        seen = await connect(tenant, channel)
        assert (seen["status"], seen["environment"], seen["country"]) == (
            "connected", "sandbox", "AR",
        )
        assert (seen["store_id"], seen["chain_id"]) == (f"{channel}-1", chain)
        assert seen["checked_at"] and seen["configured_at"]
        assert seen["error_code"] is seen["change"] is None
    detail = await ask(client, "GET", f"/admin/tenants/{tenant.id}", 200)
    expected = {"environment": "sandbox", "status": "connected", "error_code": None}
    assert [item["connection"] for item in detail["channels"]] == [expected] * 2


async def test_nothing_is_stored_if_the_channel_does_not_accept_it(
    client, tenant, db_session, fake_stack, channels
) -> None:
    before = dict(fake_stack.state.secrets)
    for changes, expected in (
        ({"client_secret": "wrong"}, (422, "CHANNEL_CREDENTIALS_REJECTED")),
        ({"store_id": "unknown"}, (422, "CHANNEL_STORE_NOT_FOUND")),
    ):
        await ask(client, "PUT", url(tenant), expected, json=connection_body(**changes))
    channels.down = True
    await ask(client, "PUT", url(tenant), (503, "CHANNEL_UNAVAILABLE"), json=connection_body())
    assert await db_session.scalar(select(ChannelConnection)) is None
    assert fake_stack.state.secrets == before
    assert (await ask(client, "GET", url(tenant), 200))["change"] is None


@pytest.mark.parametrize(
    ("channel", "changes"),
    [
        ("rappi", {"environment": "other"}), ("rappi", {"country": "ar"}),
        ("rappi", {"country": "BO"}), ("pedidosya", {"country": "BR"}),
        ("rappi", {"store_id": "a/b"}), ("rappi", {"client_id": " "}),
        ("rappi", {"chain_id": "chain-1"}), ("rappi", {"webhook_secret": WEBHOOK_SECRET}),
        ("pedidosya", {"chain_id": None}), ("pedidosya", {"webhook_secret": None}),
        ("pedidosya", {"webhook_secret": "eleven-char"}), ("rappi", {"other": "x"}),
    ],
)
async def test_what_is_not_valid(client, tenant, channels, channel, changes) -> None:
    body = connection_body(channel, **changes)
    answer = await ask(client, "PUT", url(tenant, channel), (422, "VALIDATION_ERROR"), json=body)
    assert next(iter(changes)) in answer["errors"][0]["field"]
    assert not channels.calls


async def test_the_date_is_required(client, tenant) -> None:
    body = connection_body()
    del body["expected_configured_at"]
    await ask(client, "PUT", url(tenant), (422, "VALIDATION_ERROR"), json=body)


async def test_only_the_channels_of_the_tenant(client, tenant, db_session, fake_stack) -> None:
    assert (
        await client.get(url(tenant, "glovo"), headers=ADMIN_HEADERS)
    ).status_code == 422
    await request_channel(client, tenant, "remove", "rappi")
    await ask(client, "GET", url(tenant), (404, "CHANNEL_NOT_SELECTED"))
    other = f"/admin/tenants/{uuid.uuid4()}/channels/rappi/connection"
    await ask(client, "GET", other, (404, "TENANT_NOT_FOUND"))


async def test_the_store_of_another_tenant(
    client, tenant, connect, db_session, fake_stack, settings
) -> None:
    await connect(tenant)
    other = await active_tenant(db_session, client, fake_stack, settings, name="Otro")
    answer = await ask(
        client, "PUT", url(other), (409, "CHANNEL_STORE_IN_USE"), json=connection_body()
    )
    assert tenant.slug not in str(answer) and tenant.name not in str(answer)
    # The same number in the other environment is another store.
    await connect(other, environment="production")


async def test_two_operators_at_once(client, tenant, connect) -> None:
    first = await connect(tenant)
    await ask(client, "PUT", url(tenant), (409, "STALE_DATA"), json=connection_body())
    body = connection_body(expected_configured_at=first["configured_at"])
    await ask(client, "PUT", url(tenant), 202, json=body)
    # The first one already replaced it.
    await ask(client, "PUT", url(tenant), (409, "CHANNEL_CHANGE_UNFINISHED"), json=body)
    await ask(client, "DELETE", url(tenant), (409, "CHANNEL_CHANGE_UNFINISHED"))


async def test_check_again(client, tenant, connect, channels, db_session) -> None:
    address = url(tenant, more="/check")
    await ask(client, "POST", address, (409, "CHANNEL_NOT_CONNECTED"))
    before = await connect(tenant)
    channels.rejected.add(SECRET)
    seen = await ask(client, "POST", address, 200)
    assert (seen["status"], seen["error_code"]) == (
        "credentials_rejected", "CHANNEL_CREDENTIALS_REJECTED",
    )
    channels.rejected.clear()
    channels.unknown.add("rappi-1")
    seen = await ask(client, "POST", address, 200)
    assert (seen["status"], seen["error_code"]) == ("connected", "CHANNEL_STORE_NOT_FOUND")
    channels.unknown.clear()
    seen = await ask(client, "POST", address, 200)
    assert (seen["status"], seen["error_code"]) == ("connected", None)
    assert seen["checked_at"] > before["checked_at"]
    assert seen["configured_at"] == before["configured_at"]
    channels.down = True
    await ask(client, "POST", address, (503, "CHANNEL_UNAVAILABLE"))


async def test_disconnect_asks_for_the_open_orders(
    client, tenant, connect, fake_stack, db_session
) -> None:
    await ask(client, "DELETE", url(tenant), (409, "CHANNEL_NOT_CONNECTED"))
    await connect(tenant)
    state = fake_stack.state
    [name] = [name for name in state.containers if tenant.slug in name and "medusa" in name]
    state.open_channel_orders[(name, "rappi")] = 2
    await ask(client, "DELETE", url(tenant), (409, "CHANNEL_ORDERS_OPEN"))
    state.failures.add("medusa_open_orders")
    await ask(client, "DELETE", url(tenant), (503, "TENANT_INSTANCE_UNAVAILABLE"))
    # Whoever confirms does not depend on the instance.
    confirmed = {"params": {"confirm_open_orders": True}}
    change = await ask(client, "DELETE", url(tenant), 202, **confirmed)
    assert (change["action"], change["status"]) == ("disconnect", "queued")
    again = await ask(client, "DELETE", url(tenant), 202, **confirmed)
    assert again["id"] == change["id"]


async def test_the_test_format_is_not_for_a_connected_channel(client, tenant, connect) -> None:
    await connect(tenant)
    await ask(
        client, "PUT", f"/admin/tenants/{tenant.id}/channels/rappi/source-config",
        (409, "CHANNEL_CONNECTED"), json={"hmac_secret": "other-secret"},
    )


async def test_the_activity_does_not_keep_the_keys(client, tenant, db_session) -> None:
    change = await ask(client, "PUT", url(tenant), 202, json=connection_body())
    entry = await db_session.scalar(
        select(OperatorActivity).where(OperatorActivity.reference_id == uuid.UUID(change["id"]))
    )
    assert (entry.action, entry.target_id) == ("connectChannel", "rappi")
    columns = {column.name: getattr(entry, column.name) for column in entry.__table__.columns}
    assert SECRET not in str(columns) and "the-client" not in str(columns)
    connection = await get_connection(db_session, tenant.id, Channel.RAPPI)
    assert SECRET not in str(vars(connection))


async def test_the_queue_is_down(client, tenant, monkeypatch) -> None:
    def fail(_change_id) -> None:
        raise ConnectionError

    monkeypatch.setattr(admin_channels, "enqueue_channel_change", fail)
    await ask(client, "PUT", url(tenant), (503, "SERVICE_UNAVAILABLE"), json=connection_body())
    # It was accepted: the maintenance sends it again.
    assert (await ask(client, "GET", url(tenant), 200))["change"]["status"] == "queued"


async def test_a_suspended_tenant(client, tenant, connect, db_session) -> None:
    from admin_api.domain.tenant import TenantStatus

    await connect(tenant)
    tenant.status = TenantStatus.SUSPENDED
    await db_session.commit()
    await ask(client, "GET", url(tenant), 200)
    for method, more, options in (
        ("PUT", "", {"json": connection_body()}), ("POST", "/check", {}), ("DELETE", "", {}),
    ):
        await ask(client, method, url(tenant, more=more), (409, "TENANT_SUSPENDED"), **options)
