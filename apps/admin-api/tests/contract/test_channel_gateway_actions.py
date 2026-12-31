"""Contract: specs/008-channel-integrations/contracts/channel-gateway.openapi.yaml.

What each channel receives and what its answers mean is in `tests/unit/test_channel_clients.py`.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import httpx
import pytest
import respx
import yaml
from httpx import ASGITransport, AsyncClient
from jsonschema import Draft202012Validator

from admin_api.api.deps import get_session
from admin_api.api.gateway.actions import get_channel_clients
from admin_api.core.metrics import REGISTRY
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.connections import (
    ChannelConnection,
    ConnectionEnvironment,
    ConnectionStatus,
)
from admin_api.domain.notifications import NotificationTenant
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.gateway_main import create_app
from admin_api.integrations.channels.base import ChannelRateLimited, Credentials
from admin_api.integrations.channels.pedidosya import SANDBOX_URL as PEYA
from admin_api.integrations.channels.rappi import API, SANDBOX_TOKEN_URL
from admin_api.integrations.channels.rappi import SANDBOX_URL as RAPPI
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.connections.credentials import ChannelClients, store_credentials
from admin_api.services.notifications import lifecycle
from tests.node_helpers import ROOT

CONTRACT = yaml.safe_load(
    (ROOT / "specs/008-channel-integrations/contracts/channel-gateway.openapi.yaml").read_text("utf-8")
)
RAPPI_ORDER = f"{RAPPI}{API}/orders/7"
ITEMS = [{"_id": "x", "sku": "s", "pricing": {"unit_price": 13.25}}]


class Limits:
    full = False

    async def take_rappi_list(self, client_id: str) -> None: ...

    async def remember_rappi_list(self, client_id: str, store_id: str, order_ids) -> None: ...

    async def take_pedidosya(self, client_id: str, *, recovery: bool) -> None:
        if self.full:
            raise ChannelRateLimited(9)


def peya_order(name: str = "a") -> str:
    return f"{PEYA}/v2/chains/chain-{name}/orders/7"


def assert_schema(name: str, payload: dict) -> None:
    Draft202012Validator(
        {"$ref": f"#/components/schemas/{name}", "components": CONTRACT["components"]}
    ).validate(payload)


@pytest.fixture
async def tenants(db_session, fake_stack) -> dict[str, Tenant]:
    """Two of them, `a` and `b`, with both channels. The token is token-<name>."""
    found = {}
    for name in ("a", "b"):
        tenant = Tenant(
            slug=f"tenant-{name}", name=name, country_code="AR", plan_code="pro",
            status=TenantStatus.ACTIVE,
        )
        db_session.add(tenant)
        await db_session.flush()
        await lifecycle.register_tenant(db_session, tenant_id=tenant.id, token=f"token-{name}")
        for channel in (Channel.RAPPI, Channel.PEDIDOSYA):
            db_session.add(ChannelConnection(
                tenant_id=tenant.id, channel=channel, country="AR", store_id=f"store-{name}",
                chain_id=f"chain-{name}" if channel == Channel.PEDIDOSYA else None,
                environment=ConnectionEnvironment.SANDBOX, status=ConnectionStatus.CONNECTED,
                credentials_ref=await store_credentials(
                    fake_stack.secret_store, tenant.id, channel,
                    Credentials(f"client-{name}", "the-key"),
                ),
            ))
        found[name] = tenant
    await db_session.commit()
    return found


@pytest.fixture
def limits() -> Limits:
    return Limits()


@pytest.fixture
async def gateway(settings, session_factory, fake_stack, tenants, limits):
    app = create_app(settings)
    clients = ChannelClients(settings=settings, secret_store=fake_stack.secret_store, limits=limits)

    async def session():
        async with session_factory() as opened:
            yield opened

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_channel_clients] = lambda: clients
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://gateway") as client:
        yield client


@pytest.fixture(autouse=True)
def channel():
    with respx.mock(assert_all_called=False) as router:
        token = {"access_token": "the-token", "expires_in": 7200}
        router.post(SANDBOX_TOKEN_URL).respond(json=token)
        router.post(f"{PEYA}/v2/oauth/token", name="peya_token").respond(json=token)
        yield router


def events(*names: str) -> httpx.Response:
    return httpx.Response(200, json=[
        {"event": name, "event_time": f"2026-01-01T00:0{minute}:00Z"}
        for minute, name in enumerate(names)
    ])


async def send(gateway, name: str, kind: str, delivery_by: str = "channel", *,
               token: str | None = "token-a", order: str = "7", **more) -> httpx.Response:
    body = {"action_id": str(uuid.uuid4()), "attempt": 1, "kind": kind, "delivery_by": delivery_by}
    response = await gateway.post(
        f"/internal/channels/{name}/orders/{order}/actions", json={**body, **more},
        headers={"X-Notifications-Token": token} if token else {},
    )
    assert_schema("ActionResult" if response.is_success else "Error", response.json())
    return response


async def ask(gateway, name: str, token: str = "token-a") -> httpx.Response:
    response = await gateway.get(
        f"/internal/channels/{name}/orders/7", headers={"X-Notifications-Token": token}
    )
    assert_schema("ChannelOrder" if response.is_success else "Error", response.json())
    return response


def code(response: httpx.Response) -> tuple[int, str | None]:
    return response.status_code, response.json().get("code")


async def test_accept_in_every_channel(gateway, channel) -> None:
    take = channel.put(f"{RAPPI_ORDER}/take/20").respond(200)
    order = channel.put(peya_order()).respond(json={})
    told = {"result": "confirmed", "notified": True}
    assert (await send(gateway, "rappi", "accept", minutes=20)).json() == told
    # The channel delivers it, so it does not wait for an acceptance.
    answer = await send(gateway, "pedidosya", "accept", minutes=20, items=ITEMS)
    assert answer.json() == {"result": "confirmed", "notified": False}
    assert take.call_count == 1 and not order.called
    answer = await send(gateway, "pedidosya", "accept", "merchant", minutes=20, items=ITEMS)
    assert answer.json() == told
    sent = json.loads(order.calls.last.request.content)
    assert sent["status"] == "ACCEPTED" and sent["accepted_for"]
    assert sent["items"] == [{**ITEMS[0], "status": "IN_CART"}]


async def test_reject_in_every_channel(gateway, channel) -> None:
    rappi = channel.put(f"{RAPPI_ORDER}/reject").respond(200)
    order = channel.put(peya_order()).respond(json={})
    await send(gateway, "rappi", "reject", reason="ITEM_OUT_OF_STOCK", item_ids=["p1"])
    body = json.loads(rappi.calls.last.request.content)
    assert (body["cancel_type"], body["items_ids"]) == ("ITEM_OUT_OF_STOCK", ["p1"])
    for delivery_by in ("channel", "merchant", "customer"):
        answer = await send(gateway, "pedidosya", "reject", delivery_by, reason="CLOSED", items=ITEMS)
        assert answer.json()["result"] == "confirmed"
        body = json.loads(order.calls.last.request.content)
        assert (body["status"], body["cancellation"]) == ("CANCELLED", {"reason": "CLOSED"})


@pytest.mark.parametrize(
    ("kind", "delivery_by", "transport", "told"),
    [
        ("ready", "channel", None, "READY_FOR_PICKUP"),
        ("ready", "merchant", None, None),
        ("dispatched", "channel", None, None),
        ("dispatched", "merchant", None, "DISPATCHED"),
        # The buyer picks it up: only the channel knows which one it is.
        ("ready", "customer", "LOGISTICS_DELIVERY", "READY_FOR_PICKUP"),
        ("ready", "customer", "VENDOR_DELIVERY", None),
        ("dispatched", "customer", "VENDOR_DELIVERY", "DISPATCHED"),
        ("cancel", "channel", None, "CANCELLED"),
        ("cancel", "merchant", None, "CANCELLED"),
    ],
)
async def test_the_rest_in_pedidosya(gateway, channel, kind, delivery_by, transport, told) -> None:
    order = channel.put(peya_order()).respond(json={})
    channel.get(peya_order()).respond(json={"status": "ACCEPTED", "transport_type": transport})
    more = {"reason": "CLOSED"} if kind == "cancel" else {}
    answer = await send(gateway, "pedidosya", kind, delivery_by, items=ITEMS, **more)
    assert answer.json() == {"result": "confirmed", "notified": told is not None}
    assert order.call_count == (told is not None)
    if told:
        body = json.loads(order.calls.last.request.content)
        assert (body["status"], body["items"]) == (told, [{**ITEMS[0], "status": "IN_CART"}])
        assert body.get("cancellation") == ({"reason": "CLOSED"} if kind == "cancel" else None)


async def test_the_rest_in_rappi(gateway, channel) -> None:
    ready = channel.post(f"{RAPPI_ORDER}/ready-for-pickup").respond(200)
    history = channel.get(f"{RAPPI_ORDER}/events").mock(return_value=events("taken_visible_order"))
    told = {"result": "confirmed", "notified": True}
    assert (await send(gateway, "rappi", "ready")).json() == told
    answer = await send(gateway, "rappi", "dispatched")
    assert answer.json() == {"result": "confirmed", "notified": False} and ready.call_count == 1
    # Depending on the store, Rappi marks it by itself. The order is still active.
    ready.respond(400)
    answer = await send(gateway, "rappi", "ready")
    assert answer.json() == {"result": "confirmed", "notified": False}
    history.mock(return_value=events("taken_visible_order", "ready_for_pick_up"))
    assert (await send(gateway, "rappi", "ready")).json()["result"] == "confirmed"
    history.mock(return_value=events("taken_visible_order", "cancel_by_user"))
    answer = (await send(gateway, "rappi", "ready")).json()
    assert (answer["result"], answer["status"]) == ("refused", "CANCELLED")


async def test_a_cancellation_that_is_late(gateway, channel) -> None:
    channel.put(peya_order()).respond(400)
    channel.get(peya_order()).respond(json={"status": "DISPATCHED"})
    answer = await send(gateway, "pedidosya", "cancel", "merchant", reason="CLOSED", items=ITEMS)
    assert answer.json() == {
        "result": "refused", "notified": True, "raw_status": "DISPATCHED", "status": "IN_TRANSIT",
        "error_code": "CHANNEL_ORDER_CHANGED",
    }


async def test_the_tenant_comes_from_the_token(gateway, channel) -> None:
    orders = {name: channel.put(peya_order(name)).respond(json={}) for name in ("a", "b")}
    await send(gateway, "pedidosya", "reject", reason="CLOSED", token="token-b")
    assert orders["b"].called and not orders["a"].called
    assert b"client-b" in channel["peya_token"].calls.last.request.content
    for token in (None, "other"):
        assert code(await send(gateway, "pedidosya", "reject", token=token)) == (401, "UNAUTHORIZED")
    assert (await gateway.get("/internal/channels/rappi/orders/7")).status_code == 401


async def test_the_token_is_kept_between_requests(gateway, channel) -> None:
    channel.put(peya_order()).respond(json={})
    for _ in range(3):
        await send(gateway, "pedidosya", "reject", reason="CLOSED")
    assert channel["peya_token"].call_count == 1


async def test_a_repeated_attempt_asks_first(gateway, channel) -> None:
    take = channel.put(f"{RAPPI_ORDER}/take/20").respond(200)
    channel.get(f"{RAPPI_ORDER}/events").mock(return_value=events("new_order", "taken_visible_order"))
    answer = await send(gateway, "rappi", "accept", minutes=20, attempt=2)
    assert answer.json()["result"] == "confirmed" and not take.called


@pytest.mark.parametrize(
    ("event", "status", "error"),
    [
        ("cancel_by_user", "CANCELLED", "CHANNEL_ORDER_CHANGED"),
        ("TIMEOUT", "FAILED", "CHANNEL_ORDER_CHANGED"),
        (None, None, "CHANNEL_REFUSED"),
    ],
)
async def test_an_order_that_was_already_processed(gateway, channel, event, status, error) -> None:
    channel.put(f"{RAPPI_ORDER}/take/20").respond(400)
    channel.get(f"{RAPPI_ORDER}/events").mock(return_value=events(*([event] if event else [])))
    answer = (await send(gateway, "rappi", "accept", minutes=20)).json()
    assert answer == {
        "result": "refused", "notified": True, "raw_status": event or "NOT_OFFERED",
        "error_code": error, **({"status": status} if status else {}),
    }


async def test_rejected_credentials_mark_the_connection(gateway, channel, db_session, tenants) -> None:
    channel.put(f"{RAPPI_ORDER}/take/20").respond(401)
    answer = await send(gateway, "rappi", "accept", minutes=20)
    assert code(answer) == (503, "CHANNEL_CREDENTIALS_REJECTED")
    rows = await db_session.execute(
        ChannelConnection.__table__.select().where(
            ChannelConnection.tenant_id == tenants["a"].id
        )
    )
    states = {row.channel: row.status for row in rows}
    assert states == {
        Channel.RAPPI: ConnectionStatus.CREDENTIALS_REJECTED,
        Channel.PEDIDOSYA: ConnectionStatus.CONNECTED,
    }


async def test_when_to_try_again(gateway, channel, limits) -> None:
    order = channel.put(peya_order())
    order.respond(429, headers={"Retry-After": "17"})
    answer = await send(gateway, "pedidosya", "reject", reason="CLOSED")
    assert code(answer) == (503, "CHANNEL_RATE_LIMITED") and answer.headers["Retry-After"] == "17"
    # Our own limit answers the same, without asking the channel.
    limits.full, before = True, order.call_count
    answer = await send(gateway, "pedidosya", "reject", reason="CLOSED")
    assert answer.headers["Retry-After"] == "9" and order.call_count == before
    limits.full = False
    order.respond(500)
    answer = await send(gateway, "pedidosya", "reject", reason="CLOSED")
    assert code(answer) == (503, "CHANNEL_UNAVAILABLE") and "Retry-After" not in answer.headers


async def test_secrets_that_cannot_be_read(gateway, fake_stack, monkeypatch) -> None:
    async def fail(_reference: str) -> str:
        raise IntegrationError("SECRET_NOT_FOUND", "x")

    monkeypatch.setattr(fake_stack.secret_store, "read", fail)
    assert code(await send(gateway, "rappi", "accept")) == (503, "CHANNEL_UNAVAILABLE")


async def test_without_a_connection(gateway, channel, db_session, tenants) -> None:
    table = ChannelConnection.__table__
    await db_session.execute(table.delete().where(table.c.tenant_id == tenants["a"].id))
    await db_session.commit()
    for name in ("rappi", "pedidosya"):
        assert code(await send(gateway, name, "accept")) == (409, "CHANNEL_NOT_CONNECTED")
        assert code(await ask(gateway, name)) == (409, "CHANNEL_NOT_CONNECTED")
    assert not channel.calls


@pytest.mark.parametrize("where", ["tenant", "registration"])
async def test_a_suspended_tenant(gateway, channel, db_session, tenants, where) -> None:
    if where == "tenant":
        tenants["a"].status = TenantStatus.SUSPENDED
    else:
        row = await db_session.get(NotificationTenant, tenants["a"].id)
        row.suspended_at = utcnow()
    await db_session.commit()
    assert code(await send(gateway, "rappi", "accept")) == (409, "TENANT_SUSPENDED")
    assert code(await ask(gateway, "rappi")) == (409, "TENANT_SUSPENDED")
    assert not channel.calls


async def test_what_is_not_valid(gateway, channel) -> None:
    for name, kind, more in (
        ("glovo", "accept", {}), ("rappi", "accept", {"order": "7_8"}),
        ("rappi", "accept", {"order": "7" * 65}), ("rappi", "other", {}),
        ("rappi", "accept", {"minutes": 0}), ("rappi", "accept", {"minutes": 241}),
        ("rappi", "accept", {"attempt": 0}), ("rappi", "accept", {"tenant_id": "x"}),
        ("rappi", "reject", {"item_ids": ["x"] * 101}), ("rappi", "accept", {"delivery_by": "x"}),
    ):
        assert (await send(gateway, name, kind, **more)).status_code == 422, (name, kind, more)
    # Rappi has no way to do it.
    assert code(await send(gateway, "rappi", "cancel")) == (422, "CHANNEL_ACTION_NOT_ALLOWED")
    assert not channel.calls


async def test_the_state_of_an_order(gateway, channel) -> None:
    history = channel.get(f"{RAPPI_ORDER}/events").mock(return_value=events("taken_visible_order"))
    assert (await ask(gateway, "rappi")).json() == {
        "raw_status": "taken_visible_order", "status": "IN_PREPARATION",
    }
    history.mock(return_value=events())
    channel.get(f"{RAPPI}{API}/orders/status/sent").respond(json=[])
    assert (await ask(gateway, "rappi")).json() == {"raw_status": "NOT_OFFERED", "status": None}
    channel.get(peya_order()).respond(404)
    assert code(await ask(gateway, "pedidosya")) == (404, "CHANNEL_ORDER_NOT_FOUND")


async def test_the_actions_are_counted(gateway, channel) -> None:
    def value(name: str, **labels: str) -> float:
        labels = {"channel": "rappi", "kind": "accept", **labels}
        return REGISTRY.get_sample_value(f"admin_api_channel_{name}", labels) or 0

    def counted() -> list[float]:
        outcomes = ("confirmed", "CHANNEL_UNAVAILABLE")
        return [
            *(value("actions_total", outcome=outcome) for outcome in outcomes),
            value("confirmation_seconds_count"), value("confirmation_seconds_sum"),
        ]

    before = counted()
    channel.put(f"{RAPPI_ORDER}/take/20").mock(
        side_effect=[httpx.Response(500), httpx.Response(200), httpx.Response(200)]
    )
    channel.get(f"{RAPPI_ORDER}/events").respond(500)
    when = (utcnow() - timedelta(seconds=30)).isoformat()
    for _ in range(2):
        await send(gateway, "rappi", "accept", minutes=20, requested_at=when)
    # Without the date it is counted, but nobody knows how long it took.
    await send(gateway, "rappi", "accept", minutes=20)
    confirmed, failed, measured, seconds = (b - a for a, b in zip(before, counted(), strict=True))
    assert (confirmed, failed, measured) == (2, 1, 1) and 30 <= seconds < 60
