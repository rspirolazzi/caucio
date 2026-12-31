"""No secret nor data of a buyer in what the platform writes, also when something fails (SC-008)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
import uuid

import pytest
import respx
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from admin_api.api.deps import get_session
from admin_api.api.gateway.actions import get_channel_clients
from admin_api.api.gateway.webhooks import get_secret_store
from admin_api.core.config import get_settings
from admin_api.core.metrics import metrics_output
from admin_api.domain.activity import OperatorActivity
from admin_api.domain.channels import Channel
from admin_api.gateway_main import create_app
from admin_api.main import app as admin_app
from admin_api.services.connections.credentials import ChannelClients, get_connection
from admin_api.services.connections.reconciliation import reconcile_channel
from admin_api.services.notifications import lifecycle
from tests.channel_helpers import ChannelGateway, refused, run_channel
from tests.contract.test_user_panel_orders import ITEMS
from tests.helpers import ADMIN_HEADERS, active_tenant, run_channel_change
from tests.integration.test_channel_simulator import NoLimits, local, simulator  # noqa: F401
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

RAPPI, PEYA = Channel.RAPPI, Channel.PEDIDOSYA
BUYER = {"customer_name": "Zulmira", "customer_phone": "+5491155667788", "comment": "Timbre-Roto"}
# What the body of an order says of the buyer, or only a body has.
PRIVATE = [*BUYER.values(), "5491155667788", "Calle Falsa", "MASKED", "order_detail", "IN_CART"]


async def _connect(client, engine, simulator, tenant, channel, stack, settings, texts):  # noqa: F811
    """As an operator does, also with a key that is wrong. The secrets are returned."""
    url = f"/admin/tenants/{tenant.id}/channels/{channel.value}/connection"
    async with AsyncClient(base_url=f"{simulator}/control") as control:
        store = (await control.post("/stores", json={"channel": channel.value})).json()
        body = {
            "environment": "sandbox", "country": store["country"], "store_id": store["store_id"],
            "client_id": store["client_id"], "client_secret": store["client_secret"],
            "expected_configured_at": None,
        }
        secrets = [store["client_id"], store["client_secret"], f"wrong-{uuid.uuid4()}"]
        if channel == PEYA:
            path = f"/stores/{store['store_id']}/webhook"
            hook = (await control.post(path, json={"url": "http://w.localhost"})).json()
            body |= {"chain_id": store["chain_id"], "webhook_secret": hook["secret"]}
            secrets.append(hook["secret"])
    for changes, expected in (
        ({"client_secret": secrets[2]}, 422), ({"other": secrets[1]}, 422), ({}, 202),
    ):
        answer = await client.put(url, headers=ADMIN_HEADERS, json=body | changes)
        assert answer.status_code == expected, answer.text
        texts.append(answer.text)
    change = answer.json()["id"]
    assert await run_channel_change(engine, change, stack, settings) == "succeeded"
    texts.append((await client.get(url, headers=ADMIN_HEADERS)).text)
    return store["store_id"], secrets


async def test_the_platform(
    client, engine, db_session, session_factory, fake_stack, local, simulator,  # noqa: F811
    caplog, capsys,
) -> None:
    caplog.set_level(logging.DEBUG)
    admin_app.dependency_overrides[get_settings] = lambda: local
    tenant = await active_tenant(
        db_session, client, fake_stack, local, name="Pizzeria", channels=["rappi", "pedidosya"]
    )
    texts: list[str] = []
    stores, secrets = {}, []
    for channel in (RAPPI, PEYA):
        stores[channel], more = await _connect(
            client, engine, simulator, tenant, channel, fake_stack, local, texts
        )
        secrets += more
    await lifecycle.register_tenant(db_session, tenant_id=tenant.id, token="token-of-the-tenant")
    await db_session.commit()

    gateway_app = create_app(local)

    async def session():
        async with session_factory() as opened:
            yield opened

    clients = ChannelClients(
        settings=local, secret_store=fake_stack.secret_store, limits=NoLimits(),
        medusa=fake_stack.medusa,
    )
    gateway_app.dependency_overrides |= {
        get_session: session, get_settings: lambda: local,
        get_secret_store: lambda: fake_stack.secret_store, get_channel_clients: lambda: clients,
    }
    connection = await get_connection(db_session, tenant.id, RAPPI)
    signing = json.loads(await fake_stack.secret_store.read(connection.webhook_secrets_ref))

    with respx.mock(assert_all_called=False) as router:
        router.route(host="127.0.0.1").pass_through()
        convoy = router.post(url__startswith=local.convoy_internal_url)
        async with (
            AsyncClient(base_url=f"{simulator}/control", timeout=20) as control,
            AsyncClient(transport=ASGITransport(app=gateway_app), base_url="http://g") as gateway,
        ):
            async def order(channel, **more) -> dict:
                body = {
                    "channel": channel.value, "store_id": stores[channel],
                    "delivery_by": "merchant", **BUYER, **more,
                }
                answer = await control.post("/orders", json=body)
                answer.raise_for_status()
                return answer.json()

            async def fail(channel, kind) -> None:
                body = {"channel": channel.value, "kind": kind}
                if kind != "credentials":
                    body["times"] = 1
                (await control.post("/failures", json=body)).raise_for_status()

            async def notice(body: bytes, secret: str) -> int:
                moment = str(int(time.time()))
                sign = hmac.new(secret.encode(), f"{moment}.".encode() + body, hashlib.sha256)
                answer = await gateway.post(
                    "/webhooks/pizzeria/rappi/new-order", content=body,
                    headers={"Rappi-Signature": f"t={moment},sign={sign.hexdigest()}"},
                )
                texts.append(answer.text)
                return answer.status_code

            async def act(channel, order_id, kind, **more) -> int:
                body = {
                    "action_id": str(uuid.uuid4()), "attempt": 1, "kind": kind,
                    "delivery_by": "merchant", "requested_at": "2026-05-10T12:00:00Z", **more,
                }
                answer = await gateway.post(
                    f"/internal/channels/{channel.value}/orders/{order_id}/actions", json=body,
                    headers={"X-Notifications-Token": "token-of-the-tenant"},
                )
                texts.append(answer.text)
                return answer.status_code

            # The notices: one that enters, and each way of not entering.
            body = json.dumps((await order(RAPPI))["body"]).encode()
            assert BUYER["customer_name"].encode() in body
            convoy.respond(200)
            assert await notice(body, signing["NEW_ORDER"]) == 200
            assert await notice(body, "other") == 401
            assert await notice(body[:-1], signing["NEW_ORDER"]) == 422
            assert await notice(body.replace(stores[RAPPI].encode(), b"1"), signing["NEW_ORDER"]) == 403
            convoy.respond(500, text=body.decode())
            assert await notice(body, signing["NEW_ORDER"]) == 503

            # What the merchant answers.
            for channel in (RAPPI, PEYA):
                created = await order(channel)
                more = {"items": created["body"]["items"]} if channel == PEYA else {}
                order_id = created["order_id"]
                assert await act(channel, order_id, "accept", minutes="x", **more) == 422
                for kind in ("error", "rate_limit"):
                    await fail(channel, kind)
                    assert await act(channel, order_id, "accept", minutes=15, **more) == 503
                assert await act(channel, order_id, "accept", minutes=15, **more) == 200

            # The recovery, with Convoy down and with it.
            for status in (500, 200):
                convoy.respond(status, text=body.decode())
                for channel in (RAPPI, PEYA):
                    totals = await reconcile_channel(
                        session_factory, channel, stack=fake_stack, settings=local,
                        clients=clients, limits=NoLimits(),
                    )
                    assert totals.get("failed", 0) == (status == 500), totals

            # The credentials stop working.
            for channel in (RAPPI, PEYA):
                order_id = (await order(channel))["order_id"]
                await fail(channel, "credentials")
                assert await act(channel, order_id, "reject", reason="CLOSED") == 503
            texts.append((await gateway.get("/metrics")).text)
        assert BUYER["comment"].encode() in b"".join(c.request.content for c in convoy.calls)

    rows = list(await db_session.scalars(select(OperatorActivity)))
    assert {row.outcome for row in rows} >= {"accepted", "rejected"}
    texts.append(str([{c.name: getattr(row, c.name) for c in row.__table__.columns} for row in rows]))
    for path in ("/admin/activity", f"/admin/tenants/{tenant.id}"):
        texts.append((await client.get(path, headers=ADMIN_HEADERS)).text)
    metrics = metrics_output().decode()
    assert 'admin_api_channel_notices_total{channel="rappi",event="new_order"' in metrics
    # The metrics do not even say of which tenant or store.
    for value in (str(tenant.id), tenant.slug, *stores.values()):
        assert value not in metrics

    output = capsys.readouterr()
    for event in ("channel_notice_not_delivered", "channel_request_failed", "channel_not_reconciled"):
        assert event in output.out + output.err + caplog.text
    # `respx` and the simulator are not the platform: only what it writes.
    text = "\n".join([*texts, metrics, output.out, output.err, caplog.text])
    secrets += [*signing.values(), "token-of-the-tenant", *clients_tokens(clients)]
    secrets += [value for value in fake_stack.state.secrets.values() if len(str(value)) > 8]
    assert not [value for value in [*secrets, *PRIVATE] if str(value) in text]


def clients_tokens(clients: ChannelClients) -> list[str]:
    """Those that the channels gave. There has to be some, or nothing was checked."""
    found = [str(value) for value in _strings(vars(clients)) if len(value) == 43]
    assert found
    return found


def _strings(value, depth: int = 0):
    if isinstance(value, str):
        yield value
    elif depth < 6:
        if isinstance(value, dict):
            inside = [*value.keys(), *value.values()]
        elif isinstance(value, list | tuple | set):
            inside = list(value)
        else:
            inside = list(getattr(value, "__dict__", {}).values())
        for item in inside:
            yield from _strings(item, depth + 1)


@pytest.fixture
async def merchant(postgres_container):
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(ITEMS)
        yield url


async def test_medusa(merchant) -> None:
    gateway = ChannelGateway()
    gateway.replies = [(503, {"code": "CHANNEL_UNAVAILABLE", "message": BUYER["comment"]}), refused()]
    order = {
        "channel": "rappi", "external_order_id": "R-1", "event_id": "e1", "status": "CREATED",
        "raw_status": "new_order", "mapping_missing": False, "channel_contract": "rappi-v1",
        "updated_at": "2026-05-10T12:00:00Z", "total": 184.1, "currency": "ARS",
        "respond_by": "2099-05-10T12:00:00Z", "comment": BUYER["comment"],
        "customer": {"name": BUYER["customer_name"], "phone": BUYER["customer_phone"]},
        "items": [{"external_item_id": "i", "title": "Pizza", "quantity": 1, "unit_price": 184.1}],
        "fulfilment": {
            "delivery_by": "merchant", "address": "Calle Falsa 123",
            "minutes": {"suggested": 20, "min": 10, "max": 40},
        },
    }
    out = run_channel(merchant, gateway, f"""
const logged = [];
for (const name of ["log", "info", "warn", "error"])
  console[name] = (...parts) => logged.push(parts.map((p) => p?.stack ?? String(p)).join(" "));
const {{ POST: ingest }} = await load("api/internal/orders/route.ts");
const {{ POST: compare }} = await load("api/internal/orders/compare/route.ts");
const order = {json.dumps(order)};
let broken = false;
const orders = {{
  createOrders: async (data) => {{
    if (broken) throw new Error(`Cannot save ${{JSON.stringify(data)}} ${{JSON.stringify(order)}}`);
    await pool.query(`INSERT INTO "order" (id) VALUES ('o1')`);
    return {{ id: "o1" }};
  }},
  updateOrders: async () => {{}}, createOrderLineItems: async () => {{}},
}};
const post = async (handler, body) => {{
  const out = {{ status: 200, body: null }};
  const res = {{ status(code) {{ out.status = code; return res; }}, json(value) {{ out.body = value; return res; }} }};
  await handler({{ headers: {{ "x-internal-token": "internal" }}, body, scope: {{ resolve: () => orders }} }}, res);
  return out;
}};
const answers = [await post(ingest, order), await post(ingest, {{ ...order, raw_status: null }})];
broken = true;
answers.push(await post(ingest, {{ ...order, external_order_id: "R-2", event_id: "e2" }}));
answers.push(await post(compare, {{ channel: "rappi", order_ids: ["R-1"] }}));
await want("o1", "accept"); await run(); await now(); await run();
await pool.query("ALTER TABLE channel_action RENAME TO gone");
await run().catch((error) => logged.push(error.message));
emit({{ statuses: answers.map((a) => a.status), answers, logged }});""")
    assert out["statuses"] == [201, 422, 500, 200]
    # The channel did receive two attempts, and they were logged.
    assert len(gateway.received) == 2
    text = json.dumps([out["answers"], out["logged"]], ensure_ascii=False)
    assert "order_ingested" in text and '\\"event\\":\\"channel_action\\"' in text
    assert not [value for value in [*PRIVATE, "184.1"] if value in text]
