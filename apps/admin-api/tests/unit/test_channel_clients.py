from __future__ import annotations

import asyncio
import json
import logging
import traceback
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from admin_api.integrations.channels import base
from admin_api.integrations.channels.base import (
    ActionResult,
    ChannelAction,
    ChannelActionNotAllowed,
    ChannelCredentialsRejected,
    ChannelRateLimited,
    ChannelUnavailable,
    Credentials,
    TokenCache,
)
from admin_api.integrations.channels.pedidosya import PedidosYaClient
from admin_api.integrations.channels.rappi import API, WEBHOOK_EVENTS, RappiClient

RAPPI = "https://services.rappi.com.ar"
RAPPI_TOKEN = "https://rests-integrations.auth0.com/oauth/token"
RAPPI_ORDER = f"{RAPPI}{API}/orders/1"
PEYA = "https://pedidosya.partner.deliveryhero.io"
PEYA_TOKEN = f"{PEYA}/v2/oauth/token"
PEYA_ORDER = f"{PEYA}/v2/chains/chain/orders/1"
PEYA_ORDERS = f"{PEYA}/v2/chains/chain/vendors/store/orders"
SECRETS = ("the-client", "the-secret", "the-token", "Juana")
CREDENTIALS = Credentials("the-client", "the-secret")
ITEMS = ({"_id": "a", "sku": "s", "pricing": {"unit_price": 10}, "status": "NOT_FOUND"},)


class NoLimits:
    def __init__(self) -> None:
        self.recovery: list[bool] = []
        self.lists = 0
        self.last: list[str] | None = None
        self.full = False

    async def take_rappi_list(self, client_id: str) -> None:
        if self.full:
            raise ChannelRateLimited(30)
        self.lists += 1

    async def remember_rappi_list(self, client_id: str, store_id: str, order_ids) -> None:
        self.last = order_ids

    async def recall_rappi_list(self, client_id: str, store_id: str) -> list[str] | None:
        return self.last

    async def take_pedidosya(self, client_id: str, *, recovery: bool) -> None:
        self.recovery.append(recovery)


def rappi(tokens: TokenCache | None = None, **values) -> RappiClient:
    options = {"country": "AR", "store_id": "900", "production": True, "limits": NoLimits()}
    return RappiClient(CREDENTIALS, tokens=tokens or TokenCache(), **{**options, **values})


def pedidosya(tokens: TokenCache | None = None, **values) -> PedidosYaClient:
    options = {"chain_id": "chain", "store_id": "store", "production": True, "limits": NoLimits()}
    return PedidosYaClient(CREDENTIALS, tokens=tokens or TokenCache(), **{**options, **values})


def action(kind: str, **values) -> ChannelAction:
    return ChannelAction(kind, "1", **{"delivery_by": "channel", "items": ITEMS, **values})


@pytest.fixture(autouse=True)
def channel():
    with respx.mock(assert_all_called=False) as router:
        token = {"access_token": "the-token", "expires_in": 7200}
        router.post(RAPPI_TOKEN).respond(json=token)
        router.post(PEYA_TOKEN, name="pedidosya_token").respond(json=token)
        yield router


def events(*names: str) -> httpx.Response:
    return httpx.Response(
        200,
        json=[
            {"event": name, "event_time": f"2026-01-01T00:0{minute}:00Z"}
            for minute, name in enumerate(names)
        ],
    )


# --- Tokens


async def test_rappi_token_and_header(channel) -> None:
    channel.get(f"{RAPPI_ORDER}/events").mock(return_value=events("new_order"))
    tokens = TokenCache()
    assert await rappi(tokens).get_status("1") == "new_order"
    await rappi(tokens).get_status("1")
    requests = [call.request for call in channel.calls]
    assert [str(request.url) for request in requests].count(RAPPI_TOKEN) == 1
    assert json.loads(requests[0].content) == {
        "client_id": "the-client",
        "client_secret": "the-secret",
        "audience": "https://int-public-api-v2/api",
        "grant_type": "client_credentials",
    }
    assert requests[1].headers["x-authorization"] == "bearer the-token"
    assert "authorization" not in requests[1].headers


async def test_pedidosya_token_and_header(channel) -> None:
    channel.get(PEYA_ORDER).respond(json={"status": "RECEIVED"})
    assert await pedidosya().get_status("1") == "RECEIVED"
    token, order = [call.request for call in channel.calls]
    assert token.headers["content-type"] == "application/x-www-form-urlencoded"
    assert token.content == (
        b"grant_type=client_credentials&client_id=the-client&client_secret=the-secret"
    )
    assert order.headers["authorization"] == "Bearer the-token"


async def test_the_token_is_renewed_before_it_expires(channel, monkeypatch) -> None:
    now = 1000.0
    monkeypatch.setattr(base.time, "monotonic", lambda: now)
    channel.get(PEYA_ORDER).respond(json={"status": "RECEIVED"})
    route = channel["pedidosya_token"]
    tokens = TokenCache()
    await pedidosya(tokens).get_status("1")
    now += 7200 - 61
    await pedidosya(tokens).get_status("1")
    assert route.call_count == 1
    now += 2
    await pedidosya(tokens).get_status("1")
    assert route.call_count == 2


async def test_other_credentials_do_not_use_the_same_token(channel) -> None:
    channel.get(PEYA_ORDER).respond(json={"status": "RECEIVED"})
    tokens = TokenCache()
    await pedidosya(tokens).get_status("1")
    other = pedidosya(tokens)
    other._credentials = Credentials("the-client", "replaced")
    await other.get_status("1")
    assert channel["pedidosya_token"].call_count == 2


@pytest.mark.parametrize("status_code", [401, 403])
async def test_a_revoked_token_is_renewed_once(channel, status_code) -> None:
    order = channel.get(PEYA_ORDER)
    order.side_effect = [
        httpx.Response(status_code),
        httpx.Response(200, json={"status": "RECEIVED"}),
    ]
    client = pedidosya()
    assert await client.get_status("1") == "RECEIVED"
    assert client.accepted
    assert channel["pedidosya_token"].call_count == 2


@pytest.mark.parametrize("status_code", [401, 403])
async def test_rejected_credentials(channel, status_code) -> None:
    order = channel.put(PEYA_ORDER).respond(status_code)
    client = pedidosya()
    with pytest.raises(ChannelCredentialsRejected):
        await client.send(action("reject", reason="TOO_BUSY"))
    assert order.call_count == 2
    assert not client.accepted
    channel.post(RAPPI_TOKEN).respond(status_code)
    with pytest.raises(ChannelCredentialsRejected):
        await rappi().send(action("accept"))


# --- Addresses


def test_only_the_test_environment_can_be_replaced() -> None:
    simulator = {"sandbox_url": "http://simulator/"}
    assert rappi(**simulator).base_url == RAPPI
    assert pedidosya(**simulator).base_url == PEYA
    sandbox = rappi(production=False)
    assert sandbox.base_url == "https://microservices.dev.rappi.com"
    assert sandbox.token_url == "https://rests-integrations-dev.auth0.com/oauth/token"
    assert pedidosya(production=False).base_url == "https://sandbox.partner.deliveryhero.io"
    for client in (rappi(production=False, **simulator), pedidosya(production=False, **simulator)):
        assert client.base_url == "http://simulator"
        assert client.token_url.startswith("http://simulator/")


async def test_an_identifier_cannot_change_the_address(channel) -> None:
    route = channel.route(host="services.rappi.com.ar").mock(return_value=events("new_order"))
    await rappi().get_status("../../x?y")
    path = route.calls[0].request.url.raw_path.decode()
    assert path == f"{API}/orders/..%2F..%2Fx%3Fy/events"


# --- What is sent


async def test_what_rappi_receives(channel) -> None:
    routes = [
        channel.put(f"{RAPPI_ORDER}/take/15").respond(200),
        channel.put(f"{RAPPI_ORDER}/take/").respond(200),
        channel.post(f"{RAPPI_ORDER}/ready-for-pickup").respond(200),
    ]
    reject = channel.put(f"{RAPPI_ORDER}/reject").respond(200)
    client = rappi()
    confirmed = ActionResult(True)
    assert await client.send(action("accept", minutes=15)) == confirmed
    assert await client.send(action("accept")) == confirmed
    assert await client.send(action("ready")) == confirmed
    assert all(route.call_count == 1 for route in routes)
    await client.send(action("reject", reason="ITEM_OUT_OF_STOCK", item_ids=("7",)))
    await client.send(action("reject"))
    assert [json.loads(call.request.content) for call in reject.calls] == [
        {"reason": "Sin stock", "cancel_type": "ITEM_OUT_OF_STOCK", "items_ids": ["7"]},
        {"reason": "No podemos prepararlo ahora"},
    ]


async def test_what_pedidosya_receives(channel) -> None:
    order = channel.put(PEYA_ORDER).respond(json={})
    client = pedidosya()
    before = datetime.now(UTC)
    for sent in (
        action("accept", delivery_by="merchant", minutes=20),
        action("reject", reason="TOO_BUSY"),
        action("cancel", reason="CLOSED"),
        action("ready"),
        action("dispatched", delivery_by="merchant"),
    ):
        assert await client.send(sent) == ActionResult(True)
    bodies = [json.loads(call.request.content) for call in order.calls]
    accepted_for = datetime.fromisoformat(bodies[0].pop("accepted_for"))
    assert timedelta(minutes=19, seconds=58) < accepted_for - before < timedelta(minutes=21)
    items = [{**ITEMS[0], "status": "IN_CART"}]
    common = {"order_id": "1", "items": items}
    assert bodies == [
        {**common, "status": "ACCEPTED"},
        {**common, "status": "CANCELLED", "cancellation": {"reason": "TOO_BUSY"}},
        {**common, "status": "CANCELLED", "cancellation": {"reason": "CLOSED"}},
        {**common, "status": "READY_FOR_PICKUP"},
        {**common, "status": "DISPATCHED"},
    ]


async def test_what_the_channels_do_not_have(channel) -> None:
    not_notified = ActionResult(True, notified=False)
    assert await rappi().send(action("dispatched")) == not_notified
    with pytest.raises(ChannelActionNotAllowed):
        await rappi().send(action("cancel"))
    client = pedidosya()
    assert await client.send(action("accept")) == not_notified
    assert await client.send(action("dispatched")) == not_notified
    assert await client.send(action("ready", delivery_by="merchant")) == not_notified
    assert not channel.calls


@pytest.mark.parametrize("own_delivery", [True, False])
async def test_an_order_that_the_buyer_picks_up(channel, own_delivery) -> None:
    transport = "VENDOR_DELIVERY" if own_delivery else "LOGISTICS_DELIVERY"
    channel.get(PEYA_ORDER).respond(json={"status": "RECEIVED", "transport_type": transport})
    channel.put(PEYA_ORDER).respond(json={})
    client = pedidosya()
    accept = await client.send(action("accept", delivery_by="customer"))
    ready = await client.send(action("ready", delivery_by="customer"))
    assert (accept.notified, ready.notified) == (own_delivery, not own_delivery)


# --- The result of each attempt


@pytest.mark.parametrize(
    ("kind", "names", "expected"),
    [
        # It was already so.
        ("accept", ["taken_visible_order"], ActionResult(True, True, "taken_visible_order")),
        ("ready", ["taken_visible_order", "ready_for_pick_up"], ActionResult(True, True, "ready_for_pick_up")),
        ("reject", ["cancel_by_user"], ActionResult(True, True, "cancel_by_user")),
        # The order is in another state.
        ("accept", ["cancel_by_user"], ActionResult(False, True, "cancel_by_user", "CHANNEL_ORDER_CHANGED")),
        ("reject", ["taken_visible_order"], ActionResult(False, True, "taken_visible_order", "CHANNEL_ORDER_CHANGED")),
        # The events about the courier say nothing of the state.
        ("accept", ["taken_visible_order", "domiciliary_in_store"], ActionResult(True, True, "taken_visible_order")),
        # Rappi marks it by itself.
        ("ready", ["taken_visible_order"], ActionResult(True, notified=False)),
        ("accept", [], ActionResult(False, True, "NOT_OFFERED", "CHANNEL_REFUSED")),
    ],
)
async def test_rappi_refuses(channel, kind, names, expected) -> None:
    channel.route(path__regex=r"/orders/1/(take|reject|ready)").respond(400)
    channel.get(f"{RAPPI_ORDER}/events").mock(return_value=events(*names))
    assert await rappi().send(action(kind)) == expected


@pytest.mark.parametrize(
    ("kind", "status", "expected"),
    [
        ("ready", "READY_FOR_PICKUP", ActionResult(True, True, "READY_FOR_PICKUP")),
        ("cancel", "CANCELLED", ActionResult(True, True, "CANCELLED")),
        ("ready", "CANCELLED", ActionResult(False, True, "CANCELLED", "CHANNEL_ORDER_CHANGED")),
        ("cancel", "DISPATCHED", ActionResult(False, True, "DISPATCHED", "CHANNEL_ORDER_CHANGED")),
        ("cancel", "READY_FOR_PICKUP", ActionResult(False, True, "READY_FOR_PICKUP", "CHANNEL_REFUSED")),
        ("reject", "RECEIVED", ActionResult(False, True, "RECEIVED", "CHANNEL_REFUSED")),
    ],
)
async def test_pedidosya_refuses(channel, kind, status, expected) -> None:
    channel.put(PEYA_ORDER).respond(400)
    channel.get(PEYA_ORDER).respond(json={"status": status})
    assert await pedidosya().send(action(kind)) == expected


async def test_an_order_that_the_channel_does_not_know(channel) -> None:
    channel.put(PEYA_ORDER).respond(404)
    result = await pedidosya().send(action("cancel"))
    assert result == ActionResult(False, error_code="CHANNEL_ORDER_NOT_FOUND")


async def test_too_many_requests(channel) -> None:
    channel.put(PEYA_ORDER).mock(
        side_effect=[httpx.Response(429, headers={"Retry-After": "17"}), httpx.Response(429)]
    )
    for expected in (17, 30):
        with pytest.raises(ChannelRateLimited) as exc:
            await pedidosya().send(action("cancel"))
        assert exc.value.retry_after == expected


@pytest.mark.parametrize(
    "failure", [httpx.Response(500), httpx.Response(503), httpx.ConnectError("x"), httpx.ReadError("x")]
)
async def test_the_result_is_unknown(channel, failure) -> None:
    channel.put(f"{RAPPI_ORDER}/take/").mock(side_effect=[failure])
    with pytest.raises(ChannelUnavailable):
        await rappi().send(action("accept"))


async def test_it_does_not_follow_redirections(channel) -> None:
    """They would send the token to another address."""
    channel.get(PEYA_ORDER).respond(302, headers={"Location": "https://other.test/"})
    other = channel.get("https://other.test/")
    with pytest.raises(ChannelUnavailable):
        await pedidosya().get_status("1")
    assert not other.called


async def test_every_call_waits_four_seconds(channel, monkeypatch) -> None:
    assert base.CALL_TIMEOUT_SECONDS == 4
    monkeypatch.setattr(base, "CALL_TIMEOUT_SECONDS", 0.05)

    async def slow(_request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    channel.put(PEYA_ORDER).mock(side_effect=slow)
    with pytest.raises(ChannelUnavailable):
        await asyncio.wait_for(pedidosya().send(action("cancel")), 1)


async def test_a_repeated_attempt_asks_first(channel) -> None:
    accept = channel.put(f"{RAPPI_ORDER}/take/").respond(200)
    state = channel.get(f"{RAPPI_ORDER}/events").mock(return_value=events("taken_visible_order"))
    again = action("accept", attempt=2)
    assert await rappi().send(again) == ActionResult(True, True, "taken_visible_order")
    assert not accept.called
    # The first request never arrived.
    state.mock(return_value=events("new_order"))
    assert await rappi().send(again) == ActionResult(True)
    assert accept.call_count == 1


async def test_a_lost_answer_to_a_rejection_of_rappi(channel) -> None:
    channel.put(f"{RAPPI_ORDER}/reject").respond(400)
    channel.get(f"{RAPPI_ORDER}/events").mock(return_value=events())
    assert await rappi().send(action("reject", attempt=2)) == ActionResult(True)
    first = await rappi().send(action("reject"))
    assert (first.confirmed, first.error_code) == (False, "CHANNEL_REFUSED")


# --- Queries


async def test_status_of_an_order_of_rappi_without_events(channel) -> None:
    channel.get(f"{RAPPI_ORDER}/events").mock(return_value=events())
    waiting = channel.get(f"{RAPPI}{API}/orders/status/sent")
    waiting.respond(json=[{"order_detail": {"order_id": 1}}])
    limits = NoLimits()
    assert await rappi(limits=limits).get_status("1") == "SENT"
    waiting.respond(json=[])
    assert await rappi(limits=limits).get_status("1") == "NOT_OFFERED"
    assert limits.lists == 2


async def test_orders_of_pedidosya(channel) -> None:
    route = channel.get(PEYA_ORDERS)
    route.side_effect = [
        httpx.Response(200, json={"orders": [{"order_id": n}], "total_pages": 2}) for n in (1, 2)
    ]
    limits = NoLimits()
    since = datetime(2026, 1, 1, tzinfo=UTC)
    found = await pedidosya(limits=limits).list_orders(since, since + timedelta(hours=1))
    assert [order["order_id"] for order in found] == [1, 2]
    assert limits.recovery == [True, True]
    assert dict(route.calls[1].request.url.params) == {
        "start_time": "2026-01-01T00:00:00Z",
        "end_time": "2026-01-01T01:00:00Z",
        "page_size": "100",
        "page": "2",
    }


async def test_check_store(channel) -> None:
    stores = channel.get(f"{RAPPI}{API}/stores-pa")
    stores.respond(json=[{"rappiId": 900}])
    assert await rappi().check_store()
    stores.respond(json=[{"rappiId": "901"}])
    assert not await rappi().check_store()
    orders = channel.get(PEYA_ORDERS)
    orders.respond(json={"orders": []})
    assert await pedidosya().check_store()
    for missing in (400, 404):
        orders.respond(missing)
        assert not await pedidosya().check_store()


async def test_the_notices_of_a_store(channel) -> None:
    created = channel.post(f"{RAPPI}{API}/webhook").respond(json={"secret": "s"})
    secrets: dict[str, str] = {}
    await rappi().register("https://x.test/hooks", secrets)
    assert secrets == dict.fromkeys(WEBHOOK_EVENTS, "s")
    sent = [json.loads(call.request.content) for call in created.calls]
    assert {body["event"]: body["data"][0]["url"] for body in sent} == {
        event: f"https://x.test/hooks/{path}" for event, path in WEBHOOK_EVENTS.items()
    }
    # A failure does not lose the secrets that Rappi already gave.
    created.side_effect = [httpx.Response(200, json={"secret": "new"}), httpx.Response(500)]
    with pytest.raises(ChannelUnavailable):
        await rappi().register("https://x.test/hooks", secrets)
    assert list(secrets.values()).count("new") == 1
    removed = channel.delete(url__regex=r"/webhook/\w+/remove-stores$")
    for status_code in (200, 404):
        removed.respond(status_code, json={})
        await rappi().unregister()
    assert len(removed.calls) == 2 * len(WEBHOOK_EVENTS)
    assert json.loads(removed.calls[0].request.content) == {"stores": ["900"]}
    # PedidosYa does it in its portal.
    await pedidosya().register("https://x.test/hooks", secrets)
    await pedidosya().unregister()


# --- Nothing is written anywhere


@pytest.mark.parametrize("status_code", [200, 400, 401, 404, 429, 500])
async def test_no_error_nor_log_has_what_was_sent(channel, caplog, capsys, status_code) -> None:
    caplog.set_level(logging.DEBUG)
    body = {"message": "the-token the-secret Juana"}
    channel.route(host="services.rappi.com.ar").respond(status_code, json=body)
    channel.route(url__startswith=f"{PEYA}/v2/chains").respond(status_code, json=body)
    written = [repr(CREDENTIALS)]
    for client in (rappi(), pedidosya()):
        try:
            written.append(repr(await client.send(action("reject", reason="TOO_BUSY"))))
        except Exception as exc:  # noqa: BLE001
            written.append("".join(traceback.format_exception(exc)))
    output = capsys.readouterr()
    text = "\n".join([*written, caplog.text, output.out, output.err])
    assert not [secret for secret in SECRETS if secret in text]


async def test_the_last_list_answers_while_rappi_does_not_allow_another(channel) -> None:
    """The recovery asks for the list all the time, and an expired order would never close."""
    channel.get(f"{RAPPI}{API}/orders/status/sent").respond(
        json=[{"order_detail": {"order_id": "2"}}]
    )
    channel.get(url__regex=r".*/orders/\d/events").respond(json=[])
    limits = NoLimits()
    client = rappi(limits=limits)
    limits.full = True
    with pytest.raises(ChannelRateLimited):
        await client.get_status("1")
    limits.full = False
    await client.list_orders(None, None)
    limits.full = True
    assert [await client.get_status(order) for order in "12"] == ["NOT_OFFERED", "SENT"]
    assert limits.lists == 1


async def test_the_history_of_an_order(channel) -> None:
    channel.get(f"{RAPPI_ORDER}/events").respond(json=[
        {"event": "close_order", "event_time": "2026-01-01T10:09:00Z"},
        {"event": "arrive", "event_time": "2026-01-01T10:08:00Z"},
        {"event": "taken_visible_order", "event_time": "2026-01-01T10:01:00Z"},
    ])
    channel.get(PEYA_ORDER).respond(json={"status": "RECEIVED"})
    history = await rappi().order_history("1")
    assert [event["event"] for event in history] == ["taken_visible_order", "close_order"]
    limits = NoLimits()
    assert await pedidosya(limits=limits).order_history("1") == [{"status": "RECEIVED"}]
    assert limits.recovery == [True]
