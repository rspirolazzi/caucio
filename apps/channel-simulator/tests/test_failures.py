"""What goes wrong on purpose, and the limits that nobody has to ask for."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from channel_simulator import rappi
from test_channels import API, Platform, _pedidosya, _put, _rappi


@pytest.fixture
async def platform():
    item = Platform(shuffle_seconds=0.2)
    yield item
    await item.http.aclose()


async def fail(platform: Platform, kind: str, **values) -> None:
    body = {"channel": platform.store["channel"], "kind": kind, **values}
    response = await platform.http.post("/control/failures", json=body)
    assert response.status_code == 201, response.text


async def active(platform: Platform) -> list[dict]:
    return (await platform.http.get("/control/failures")).json()


async def received(platform: Platform) -> list[tuple]:
    items = (await platform.http.get("/control/received")).json()
    return [(item["action"], item["status_code"], item["failure"]) for item in items]


async def take(platform: Platform, order_id: str) -> httpx.Response:
    return await platform.call("PUT", f"{API}/orders/{order_id}/take/15")


async def status(platform: Platform, order_id: str) -> str:
    orders = (await platform.http.get("/control/orders")).json()
    return next(order["status"] for order in orders if order["order_id"] == order_id)


@pytest.mark.parametrize(
    ("kind", "code", "done"),
    [("error", 500, "SENT"), ("rate_limit", 429, "SENT"), ("lost_answer", 504, "TAKEN")],
)
async def test_what_rappi_answers(platform, kind, code, done) -> None:
    await _rappi(platform)
    order_id = await platform.order()
    await fail(platform, kind, times=1)
    # The queries do not use it up.
    await platform.call("GET", f"{API}/orders/{order_id}/events")
    response = await take(platform, order_id)
    assert (response.status_code, await status(platform, order_id)) == (code, done)
    assert response.headers.get("retry-after") == ("5" if code == 429 else None)
    assert await active(platform) == []
    # The next one is normal. What was already done is not done twice.
    again = 400 if done == "TAKEN" else 200
    assert (await take(platform, order_id)).status_code == again
    seen = 200 if kind == "lost_answer" else code
    assert await received(platform) == [("take", seen, kind), ("take", again, None)]


@pytest.mark.parametrize(
    ("kind", "code", "done"),
    [
        ("error", 500, "RECEIVED"),
        ("rate_limit", 429, "RECEIVED"),
        ("lost_answer", 504, "READY_FOR_PICKUP"),
    ],
)
async def test_what_pedidosya_answers(platform, kind, code, done) -> None:
    await _pedidosya(platform)
    order_id = await platform.order()
    await fail(platform, kind)
    assert await _put(platform, order_id, "READY_FOR_PICKUP") == code
    assert await status(platform, order_id) == done
    assert await active(platform) == [{"channel": "pedidosya", "kind": kind, "times": None}]
    await platform.http.delete(f"/control/failures/pedidosya/{kind}")
    assert await active(platform) == []
    seen = 200 if kind == "lost_answer" else code
    assert await received(platform) == [("READY_FOR_PICKUP", seen, kind)]


async def test_what_is_refused_does_not_use_up_a_lost_answer(platform) -> None:
    await _rappi(platform)
    await fail(platform, "lost_answer", times=1)
    assert (await take(platform, "0")).status_code == 404
    assert len(await active(platform)) == 1


async def test_a_delay(platform) -> None:
    await _rappi(platform)
    order_id = await platform.order()
    await fail(platform, "delay", times=2, seconds=0.2)
    start = asyncio.get_running_loop().time()
    assert (await take(platform, order_id)).status_code == 200
    assert asyncio.get_running_loop().time() - start >= 0.19
    assert (await active(platform))[0]["times"] == 1
    assert await received(platform) == [("take", 200, "delay")]


async def test_a_failure_is_only_of_its_channel(platform) -> None:
    await _rappi(platform)
    order_id = await platform.order()
    body = {"channel": "pedidosya", "kind": "error"}
    await platform.http.post("/control/failures", json=body)
    assert (await take(platform, order_id)).status_code == 200


async def test_rejected_credentials(platform) -> None:
    for connect, path, code in (
        (_rappi, f"{API}/stores-pa", 401),
        (_pedidosya, "/v2/chains/x/orders/1", 401),
    ):
        await connect(platform)
        await fail(platform, "credentials")
        assert (await platform.call("GET", path)).status_code == code
        keys = {name: platform.store[name] for name in ("client_id", "client_secret")}
        keys |= {"grant_type": "client_credentials", "audience": "a"}
        if platform.store["channel"] == "rappi":
            token = await platform.http.post("/oauth/token", json=keys)
        else:
            token = await platform.http.post("/v2/oauth/token", data=keys)
        assert token.status_code in (400, 401)
        # The orders still arrive: the channel does not need the credentials for that.
        platform.notices.clear()
        await platform.order()
        await platform.state.settle()
        assert len(platform.notices) == 1
        await platform.http.delete(f"/control/failures/{platform.store['channel']}/credentials")
        assert (await platform.call("GET", path)).status_code != code
    body = {"channel": "rappi", "kind": "credentials", "times": 1}
    assert (await platform.http.post("/control/failures", json=body)).status_code == 422


async def test_a_repeated_notice(platform) -> None:
    await _pedidosya(platform)
    await fail(platform, "repeat_notices", times=1)
    for _ in range(2):
        await platform.order()
        await platform.state.settle()
    first, again, other = platform.notices
    assert first.content == again.content != other.content


async def test_notices_in_another_order(platform) -> None:
    await _rappi(platform)
    await fail(platform, "shuffle_notices", times=1)
    order_id = await platform.order()
    other = await platform.order()
    assert await platform.advance(order_id, "cancelled") == 200
    bodies = [json.loads(notice.content) for notice in platform.notices]
    seen = [body.get("order_id") or body["order_detail"]["order_id"] for body in bodies]
    assert seen == [other, order_id, order_id]
    assert [body.get("event") for body in bodies] == [None, "cancel_by_user", None]


async def test_a_notice_does_not_wait_for_ever(platform) -> None:
    await _pedidosya(platform)
    await fail(platform, "shuffle_notices", times=1)
    await platform.order()
    await platform.state.settle()
    assert len(platform.notices) == 1


async def test_the_limit_of_rappi(platform) -> None:
    await _rappi(platform)
    path = f"{API}/orders/status/sent"
    assert (await platform.call("GET", path)).status_code == 200
    limited = await platform.call("GET", f"{API}/orders")
    assert limited.status_code == 429 and 40 <= int(limited.headers["retry-after"]) <= 46
    # It is of the account, and only of the lists.
    assert (await platform.call("GET", f"{API}/stores-pa")).status_code == 200
    await _rappi(platform)
    assert (await platform.call("GET", path)).status_code == 200


async def test_the_limit_of_rappi_ends() -> None:
    platform = Platform(rappi_list_seconds=0.1)
    await _rappi(platform)
    for code in (200, 429):
        response = await platform.call("GET", f"{API}/orders/status/sent")
        assert response.status_code == code
    await asyncio.sleep(0.12)
    assert (await platform.call("GET", f"{API}/orders/status/sent")).status_code == 200
    await platform.http.aclose()


async def test_the_limit_of_pedidosya(platform) -> None:
    await _pedidosya(platform)
    path = f"/v2/chains/{platform.store['chain_id']}/orders/1"
    codes = [(await platform.call("GET", path)).status_code for _ in range(61)]
    assert codes == [404] * 60 + [429]


@pytest.mark.parametrize(
    ("answer", "enabled"),
    [
        (httpx.Response(200, json={"status": "OK"}), True),
        (httpx.Response(200, json={"status": "UNAVAILABLE"}), False),
        (httpx.Response(200, text="OK"), False),
        (httpx.Response(503, json={"status": "OK"}), False),
        (httpx.ConnectError("down"), False),
    ],
)
async def test_the_ping_of_rappi(platform, answer, enabled) -> None:
    await _rappi(platform)
    webhook = {"event": "PING", "data": [{"url": "http://webhooks.localhost/ping"}]}
    secret = (await platform.call("POST", f"{API}/webhook", webhook)).json()["secret"]
    pings = []

    def receive(request: httpx.Request) -> httpx.Response:
        pings.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    platform.state.transport = httpx.MockTransport(receive)
    (store,) = platform.state.stores.values()
    await rappi.ping(platform.state, store)
    (ping,) = pings
    assert json.loads(ping.content) == {"store_id": store.store_id}
    parts = dict(part.split("=") for part in ping.headers["rappi-signature"].split(","))
    assert parts["sign"] == rappi.signature(ping.content, secret, parts["t"])
    (view,) = (await platform.http.get("/control/stores")).json()
    assert view["enabled"] is enabled and view["checked_at"]
    # A store that is off receives no orders, and it comes back with the next answer.
    body = {"channel": "rappi", "store_id": store.store_id}
    created = await platform.http.post("/control/orders", json=body)
    assert created.status_code == (201 if enabled else 409)
    platform.state.transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"status": "OK"})
    )
    await rappi.ping(platform.state, store)
    assert (await platform.http.post("/control/orders", json=body)).status_code == 201
    # It would hide the notices of the orders.
    await platform.state.settle()
    assert "PING" not in (await platform.http.get("/control/sent")).text


async def test_the_pings_are_alone() -> None:
    platform = Platform(rappi_ping_seconds=0.05)
    await _rappi(platform)
    webhook = {"event": "PING", "data": [{"url": "http://webhooks.localhost/ping"}]}
    await platform.call("POST", f"{API}/webhook", webhook)
    app = platform.http._transport.app
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0.3)
    count = len(platform.notices)
    assert count >= 2
    await asyncio.sleep(0.1)
    assert len(platform.notices) == count
    await platform.http.aclose()


async def test_an_order_that_changes(platform) -> None:
    await _pedidosya(platform)
    order_id = await platform.order(cash=True)
    await platform.state.settle()
    assert await platform.advance(order_id, "modified") == 200
    before, after = [json.loads(notice.content) for notice in platform.notices]
    assert after["status"] == "RECEIVED"
    assert after["sys"]["updated_at"] >= before["sys"]["updated_at"]
    quantities = [body["items"][0]["pricing"]["quantity"] for body in (before, after)]
    assert quantities == [2, 3]
    difference = after["payment"]["order_total"] - before["payment"]["order_total"]
    assert round(difference, 2) == 184.10
    assert after["payment"]["collect_at_pickup"] == after["payment"]["order_total"]
    await _rappi(platform)
    assert await platform.advance(await platform.order(), "modified") == 409
