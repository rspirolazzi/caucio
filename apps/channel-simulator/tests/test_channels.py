from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from channel_simulator import pedidosya, rappi
from channel_simulator.main import create_app
from channel_simulator.state import State

API = rappi.API


class Platform:
    """The simulator, and what the platform receives from it."""

    def __init__(self, **options) -> None:
        self.notices: list[httpx.Request] = []

        def receive(request: httpx.Request) -> httpx.Response:
            self.notices.append(request)
            return httpx.Response(200)

        self.state = State(transport=httpx.MockTransport(receive), **options)
        transport = httpx.ASGITransport(app=create_app(self.state))
        self.http = httpx.AsyncClient(transport=transport, base_url="http://simulator")
        self.headers: dict[str, str] = {}
        self.store: dict = {}

    async def connect(self, channel: str) -> dict:
        response = await self.http.post("/control/stores", json={"channel": channel})
        self.store = store = response.json()
        keys = {"client_id": store["client_id"], "client_secret": store["client_secret"]}
        if channel == "rappi":
            keys |= {"audience": "a", "grant_type": "client_credentials"}
            token = await self.http.post("/oauth/token", json=keys)
            self.headers = {"x-authorization": f"bearer {token.json()['access_token']}"}
        else:
            keys |= {"grant_type": "client_credentials"}
            token = await self.http.post("/v2/oauth/token", data=keys)
            self.headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
        return store

    async def order(self, **values) -> str:
        body = {"channel": self.store["channel"], "store_id": self.store["store_id"], **values}
        response = await self.http.post("/control/orders", json=body)
        assert response.status_code == 201, response.text
        return response.json()["order_id"]

    async def call(self, method: str, path: str, body=None) -> httpx.Response:
        response = await self.http.request(method, path, json=body, headers=self.headers)
        await self.state.settle()
        return response

    async def advance(self, order_id: str, step: str) -> int:
        path = f"/control/orders/{self.store['channel']}/{order_id}/advance"
        return (await self.call("POST", path, {"step": step})).status_code


@pytest.fixture
async def platform():
    item = Platform()
    yield item
    await item.http.aclose()


def test_the_signatures_of_the_documentation() -> None:
    # The example of Rappi, calculated apart with its own rule: HMAC-SHA256 of "timestamp.body".
    import hashlib
    import hmac

    content = b'{ "message" : "this is an example" }'
    expected = hmac.new(b"secret", b"123456." + content, hashlib.sha256).hexdigest()
    assert rappi.signature(content, "secret", "123456") == expected
    assert pedidosya.signature(content, "secret") == (
        hmac.new(b"secret", content, hashlib.sha256).hexdigest()
    )


# --- Rappi


async def _rappi(platform: Platform) -> str:
    await platform.connect("rappi")
    webhook = {
        "event": "NEW_ORDER",
        "data": [{"url": "http://webhooks.localhost/x", "stores": [platform.store["store_id"]]}],
    }
    secret = (await platform.call("POST", f"{API}/webhook", webhook)).json()["secret"]
    for event in ("ORDER_OTHER_EVENT", "ORDER_EVENT_CANCEL"):
        webhook["event"] = event
        await platform.call("POST", f"{API}/webhook", webhook)
    return secret


async def test_rappi_needs_a_token(platform) -> None:
    for headers in ({}, {"x-authorization": "bearer x"}, {"Authorization": "Bearer x"}):
        response = await platform.http.get(f"{API}/stores-pa", headers=headers)
        assert response.status_code == 401
    wrong = await platform.http.post("/oauth/token", json={"client_id": "a"})
    assert wrong.status_code == 401


async def test_the_notice_of_a_new_order_of_rappi(platform) -> None:
    secret = await _rappi(platform)
    order_id = await platform.order(delivery_by="merchant")
    await platform.state.settle()
    (notice,) = platform.notices
    parts = dict(part.split("=") for part in notice.headers["rappi-signature"].split(","))
    assert parts["sign"] == rappi.signature(notice.content, secret, parts["t"])
    body = json.loads(notice.content)
    assert body["order_detail"]["order_id"] == order_id
    assert body["order_detail"]["totals"]["total_order"] == 2 * (184.10 + 20.5) + 30
    assert body["customer"]["first_name"] == "Persona"
    assert body["store"]["internal_id"] == platform.store["store_id"]


async def test_a_store_without_notices(platform) -> None:
    await _rappi(platform)
    path = f"{API}/webhook/NEW_ORDER/remove-stores"
    assert (await platform.call("DELETE", path, {"stores": ["1"]})).status_code == 404
    for _ in range(2):
        answer = await platform.call("DELETE", path, {"stores": [platform.store["store_id"]]})
        assert answer.status_code == 200
    await platform.order()
    await platform.state.settle()
    assert platform.notices == []


async def test_the_cycle_of_rappi(platform) -> None:
    platform.state.rappi_list_seconds = 0
    await _rappi(platform)
    order_id = await platform.order()
    path = f"{API}/orders/{order_id}"
    assert (await platform.call("POST", f"{path}/ready-for-pickup")).status_code == 400
    assert (await platform.call("GET", f"{path}/events")).json() == []
    waiting = (await platform.call("GET", f"{API}/orders/status/sent")).json()
    assert len(waiting) == 1
    assert (await platform.call("PUT", f"{path}/take/15")).status_code == 200
    assert (await platform.call("PUT", f"{path}/take/15")).status_code == 400
    assert (await platform.call("PUT", f"{path}/reject", {"reason": "x"})).status_code == 400
    assert (await platform.call("GET", f"{API}/orders/status/sent")).json() == []
    assert (await platform.call("POST", f"{path}/ready-for-pickup")).status_code == 200
    for step in ("courier_at_store", "picked_up", "delivered"):
        assert await platform.advance(order_id, step) == 200
    assert await platform.advance(order_id, "cancelled") == 409
    events = [event["event"] for event in (await platform.call("GET", f"{path}/events")).json()]
    assert events[::-1] == [
        "taken_visible_order",
        "ready_for_pick_up",
        "domiciliary_in_store",
        "hand_to_domiciliary",
        "arrive",
        "close_order",
    ]
    assert len(platform.notices) == 1 + len(events)


async def test_how_rappi_rejects(platform) -> None:
    await _rappi(platform)
    order_id = await platform.order()
    path = f"{API}/orders/{order_id}/reject"
    assert (await platform.call("PUT", path, {})).status_code == 400
    for kind in ("OTHER", "ITEM_NOT_FOUND"):
        body = {"reason": "x", "cancel_type": kind}
        assert (await platform.call("PUT", path, body)).status_code == 400
    body = {"reason": "x", "cancel_type": "ITEM_NOT_FOUND", "items_ids": ["1"]}
    assert (await platform.call("PUT", path, body)).status_code == 200
    received = (await platform.call("GET", "/control/received")).json()
    assert [item["status_code"] for item in received] == [400, 400, 400, 200]


async def test_an_order_of_rappi_expires() -> None:
    platform = Platform(rappi_expiry_seconds=0.05)
    await _rappi(platform)
    order_id = await platform.order()
    await asyncio.sleep(0.2)
    assert (await platform.call("PUT", f"{API}/orders/{order_id}/take/5")).status_code == 400
    assert (await platform.call("GET", f"{API}/orders/status/sent")).json() == []
    await platform.http.aclose()


async def test_a_store_does_not_see_the_orders_of_another(platform) -> None:
    await _rappi(platform)
    order_id = await platform.order()
    await platform.connect("rappi")
    assert (await platform.call("GET", f"{API}/orders/{order_id}/events")).status_code == 404


async def test_where_the_notices_are_delivered() -> None:
    platform = Platform(deliver_to="http://traefik:81")
    await _rappi(platform)
    await platform.order()
    await platform.state.settle()
    (notice,) = platform.notices
    assert str(notice.url) == "http://traefik:81/x"
    assert notice.headers["host"] == "webhooks.localhost"
    await platform.http.aclose()


# --- PedidosYa


async def _pedidosya(platform: Platform) -> str:
    store = await platform.connect("pedidosya")
    path = f"/control/stores/{store['store_id']}/webhook"
    return (await platform.call("POST", path, {"url": "http://webhooks.localhost/x"})).json()["secret"]


async def _put(platform: Platform, order_id: str, status: str, **values) -> int:
    path = f"/v2/chains/{platform.store['chain_id']}/orders/{order_id}"
    order = (await platform.call("GET", path)).json()
    body = {"order_id": order_id, "status": status, "items": order["items"], **values}
    return (await platform.call("PUT", path, body)).status_code


async def test_the_notice_of_a_new_order_of_pedidosya(platform) -> None:
    secret = await _pedidosya(platform)
    order_id = await platform.order()
    await platform.state.settle()
    (notice,) = platform.notices
    assert notice.headers["x-dh-signature"] == pedidosya.signature(notice.content, secret)
    body = json.loads(notice.content)
    assert (body["order_id"], body["status"]) == (order_id, "RECEIVED")
    assert body["customer"]["phone_number"] == "***"


async def test_an_order_that_the_merchant_delivers(platform) -> None:
    await _pedidosya(platform)
    order_id = await platform.order(delivery_by="merchant")
    assert await _put(platform, order_id, "ACCEPTED") == 400
    assert await _put(platform, order_id, "READY_FOR_PICKUP") == 400
    assert await _put(platform, order_id, "ACCEPTED", accepted_for="2026-01-01T00:00:00Z") == 200
    assert await _put(platform, order_id, "DISPATCHED") == 200
    assert await _put(platform, order_id, "CANCELLED", cancellation={"reason": "CLOSED"}) == 400
    statuses = [json.loads(notice.content)["status"] for notice in platform.notices]
    assert statuses == ["RECEIVED", "DISPATCHED"]


async def test_an_order_that_pedidosya_delivers(platform) -> None:
    await _pedidosya(platform)
    first, second, third = [await platform.order() for _ in range(3)]
    assert await _put(platform, first, "ACCEPTED", accepted_for="x") == 400
    assert await _put(platform, first, "READY_FOR_PICKUP") == 200
    assert await platform.advance(first, "picked_up") == 200
    assert await _put(platform, second, "CANCELLED") == 400
    # It does not tell the partner what the partner did.
    platform.notices.clear()
    assert await _put(platform, second, "CANCELLED", cancellation={"reason": "TOO_BUSY"}) == 200
    assert platform.notices == []
    assert await platform.advance(third, "cancelled") == 200
    assert json.loads(platform.notices[0].content)["status"] == "CANCELLED"


async def test_the_orders_of_a_store_by_pages(platform) -> None:
    store = await platform.connect("pedidosya")
    for _ in range(3):
        await platform.order()
    path = f"/v2/chains/{store['chain_id']}/vendors/{store['store_id']}/orders"
    page = (await platform.call("GET", f"{path}?page_size=2&page=2")).json()
    assert (len(page["orders"]), page["total_pages"]) == (1, 2)
    past = "end_time=2020-01-01T00:00:00Z&start_time=2019-01-01T00:00:00Z"
    assert (await platform.call("GET", f"{path}?{past}")).json()["orders"] == []
    assert (await platform.call("GET", f"{path}?page_size=501")).status_code == 400


async def test_pedidosya_needs_a_token_and_its_own_chain(platform) -> None:
    await platform.connect("pedidosya")
    path = "/v2/chains/other/orders/1"
    assert (await platform.http.get(path)).status_code == 401
    assert (await platform.call("GET", path)).status_code == 403


async def test_nothing_shows_the_credentials(platform) -> None:
    store = await platform.connect("pedidosya")
    await _put(platform, await platform.order(), "READY_FOR_PICKUP")
    shown = ""
    for name in ("orders", "received", "sent"):
        shown += (await platform.call("GET", f"/control/{name}")).text
    assert store["client_secret"] not in shown
    assert platform.headers["Authorization"].removeprefix("Bearer ") not in shown
