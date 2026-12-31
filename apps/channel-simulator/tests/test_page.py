"""The page, used as a browser without JavaScript would do it."""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser

import pytest

from channel_simulator import control, page
from channel_simulator.failures import Kind
from test_channels import API, Platform, _pedidosya, _put


@pytest.fixture
async def platform():
    item = Platform()
    yield item
    await item.http.aclose()


class Forms(HTMLParser):
    """The address and the hidden fields of every form."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.found: list[tuple[str, dict[str, str]]] = []
        self.feed(text)

    def handle_starttag(self, tag, attrs) -> None:
        values = dict(attrs)
        if tag == "form":
            self.found.append((values["action"], {}))
        if tag == "input" and values.get("type") == "hidden":
            self.found[-1][1][values["name"]] = values["value"]


async def home(platform: Platform) -> str:
    response = await platform.http.get("/")
    assert response.status_code == 200 and "script-src" in response.headers[
        "content-security-policy"
    ]
    return response.text


async def send(platform: Platform, path: str, **form: str) -> str:
    """Where it goes afterwards."""
    response = await platform.http.post(f"/page/{path}", data=form)
    await platform.state.settle()
    assert response.status_code == 303, response.text
    return response.headers["location"]


async def press(platform: Platform, path: str, **wanted: str) -> str:
    """One of the buttons that the page shows."""
    [fields] = [
        fields
        for action, fields in Forms(await home(platform)).found
        if action == f"/page/{path}" and wanted.items() <= fields.items()
    ]
    return await send(platform, path, **fields)


def text(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", " ", html))


async def test_the_way_of_an_order(platform) -> None:
    form = {"channel": "pedidosya", "name": "Ñandú", "country": "AR", "url": "http://w.localhost/x"}
    created = await platform.http.post("/page/stores", data=form)
    assert created.status_code == 201
    (store,) = platform.state.stores.values()
    webhook = store.webhooks["order"]
    for value in (store.store_id, store.chain_id, store.client_secret, webhook.secret):
        assert value in created.text
    chosen = f"pedidosya:{store.store_id}"
    assert chosen in await home(platform)
    place = await send(
        platform, "orders", store=chosen, delivery_by="channel", product="Té & <b>", price="10.5",
        quantity="2", comment="Sin azúcar", scheduled_in_minutes="60", cash="on",
    )
    assert place == "/#pedidos"
    (order,) = platform.state.orders.values()
    assert order.body["payment"]["order_total"] == 21
    assert (order.body["isPreorder"], order.body["comment"]) == (True, "Sin azúcar")
    assert "Espera respuesta" in await home(platform)
    await press(platform, "advance", step="modified")
    await press(platform, "advance", step="cancelled")
    shown = await home(platform)
    assert "Cancelado" in shown and "Terminado" in shown
    assert not [action for action, _ in Forms(shown).found if action == "/page/advance"]
    assert len(platform.notices) == 3


async def test_every_failure(platform) -> None:
    kinds = list(page.FAILURES)
    assert kinds == list(Kind.__args__)
    for kind in kinds:
        assert await send(
            platform, "failures", channel="rappi", kind=kind, times="3", seconds="2"
        ) == "/#fallas"
    active = platform.state.failures.active
    assert active == {("rappi", kind): None if kind == "credentials" else 3 for kind in kinds}
    assert platform.state.failures.delay_seconds == 2
    for kind in kinds:
        assert page.FAILURES[kind][0] in await home(platform)
        await press(platform, "failures/stop", channel="rappi", kind=kind)
    assert active == {}
    assert "Ninguna falla activa" in await home(platform)


async def test_what_the_platform_asked_for(platform) -> None:
    await _pedidosya(platform)
    first, second = await platform.order(), await platform.order()
    await send(platform, "failures", channel="pedidosya", kind="lost_answer", times="1")
    assert await _put(platform, first, "READY_FOR_PICKUP") == 504
    reason = {"reason": "TOO_BUSY", "note": "<script>alert(1)</script>"}
    assert await _put(platform, second, "CANCELLED", cancellation=reason) == 200
    shown = await home(platform)
    assert "200 · Perder la respuesta" in shown and "TOO_BUSY" in shown
    assert "<script>alert" not in shown
    assert platform.store["client_secret"] not in shown
    assert platform.store["client_id"] not in shown
    assert platform.headers["Authorization"].split()[1] not in shown
    secret = next(iter(platform.state.stores.values())).webhooks["order"].secret
    assert secret not in shown


async def test_the_names_that_it_shows(platform) -> None:
    """Whoever adds a step or a state has to write it in Spanish."""
    steps = control.Step.model_fields["step"].annotation.__args__
    assert set(steps) == set(page.STEPS)
    assert not re.search(r"\$\w", text(await home(platform)).split("const local")[0])


async def test_a_store_that_rappi_turned_off(platform) -> None:
    await platform.connect("rappi")
    webhook = {"event": "NEW_ORDER", "data": [{"url": "http://x"}]}
    await platform.call("POST", f"{API}/webhook", webhook)
    (store,) = platform.state.stores.values()
    assert "Conectado" in await home(platform)
    store.enabled = False
    assert "Apagado por Rappi" in await home(platform)
    where = await send(platform, "orders", store=f"rappi:{store.store_id}")
    assert where == "/?error=apagado"
    assert "no contestó el control" in (await platform.http.get(where)).text


@pytest.mark.parametrize(
    ("path", "form", "error"),
    [
        ("stores", {"channel": "other"}, "datos"),
        ("stores", {"channel": "pedidosya", "url": "javascript:x"}, "datos"),
        ("webhook", {"store_id": "x", "url": "http://x"}, "local"),
        ("orders", {}, "datos"),
        ("orders", {"store": "rappi:1"}, "local"),
        ("orders", {"store": "rappi:1", "product": "x", "price": "-1"}, "datos"),
        ("advance", {"channel": "rappi", "order_id": "1", "step": "cancelled"}, "pedido"),
        ("advance", {"step": "other"}, "datos"),
        ("failures", {"channel": "rappi", "kind": "other"}, "datos"),
        ("failures", {"channel": "rappi", "kind": "error", "times": "0"}, "datos"),
    ],
)
async def test_what_is_wrong(platform, path, form, error) -> None:
    assert await send(platform, path, **form) == f"/?error={error}"
    assert page.ERRORS[error] in (await platform.http.get(f"/?error={error}")).text
    assert platform.state.stores == {}


async def test_only_its_own_page_can_use_the_forms(platform) -> None:
    form = {"channel": "rappi"}
    for origin, code in (("http://evil.example", 403), ("null", 403), ("http://simulator", 201)):
        response = await platform.http.post("/page/stores", data=form, headers={"Origin": origin})
        assert response.status_code == code
    shown = (await platform.http.get("/?error=%3Cscript%3E")).text
    assert 'role="alert"' not in shown
