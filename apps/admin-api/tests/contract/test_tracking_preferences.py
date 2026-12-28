"""Preferences of the consumer, Telegram linking and the link that the merchant shares."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml
from jsonschema import Draft202012Validator

from tests.dispatch_helpers import Gateway as DispatchGateway
from tests.dispatch_helpers import Tenant as DispatchTenant
from tests.node_helpers import ROOT, run_medusa
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

CONTRACTS = ROOT / "specs/004-order-notifications/contracts"
PUBLIC, INTERNAL = (
    yaml.safe_load((CONTRACTS / name).read_text("utf-8"))
    for name in ("public-tracking.openapi.yaml", "medusa-notifications.openapi.yaml")
)
ANA = {"email": "ana@example.com", "phone": "+5491155550000"}
CHANGED, CANCELLED, CREATED = "order.status_changed", "order.cancelled", "order.created"


def assert_schema(schema: dict, payload: dict, contract: dict = PUBLIC) -> None:
    Draft202012Validator({**schema, "components": contract["components"]}).validate(payload)


def ref(name: str) -> dict:
    return {"$ref": f"#/components/schemas/{name}"}


class LinkGateway:
    """Only the Telegram operations."""

    def __init__(self) -> None:
        self.linked = False
        self.fails = False
        self.calls: list[tuple[str, str]] = []
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                gateway.calls.append((self.command, self.path.rsplit("/internal/", 1)[1]))
                if gateway.fails:
                    status, body = 503, {"code": "PROVIDER_UNAVAILABLE", "message": "x"}
                elif self.command == "POST":
                    status, body = 201, {"url": "https://t.me/shop_bot?start=abc"}
                else:
                    status, body = 200, {"linked": gateway.linked}
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = _handle

            def log_message(self, *_args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/internal/notifications"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def link_gateway():
    gateway = LinkGateway()
    yield gateway
    gateway.server.shutdown()


def run(url: str, body: str, gateway_url: str = ""):
    """`get`, `put` and `link` use the link of an order; `share` and `revoke` use a role."""
    return run_medusa(
        f"""
const pool = database({json.dumps(url)});
const tracking = await load("api/public/tracking/route.ts");
const preferences = await load("api/public/tracking/preferences/route.ts");
const telegram = await load("api/public/tracking/telegram-link/route.ts");
const share_ = await load("api/internal/notifications/orders/[order_id]/tracking-link/route.ts");
const {{ attachConsumer }} = await load("services/notifications/recipients.ts");
const {{ ensureTrackingLink, trackingToken }} = await load("services/notifications/tracking-links.ts");
const {{ transitionOrder, withTransaction }} = await load("services/order-state-transitions.ts");
const call = async (handler, headers, body, params = {{}}) => {{
  let status = 200, answer = null;
  const res = {{ status(c) {{ status = c; return res; }}, json(b) {{ answer = b; return res; }},
                 send(b) {{ answer = b ?? null; return res; }}, setHeader() {{ return res; }} }};
  await handler({{ headers, body, query: {{}}, params }}, res);
  return [status, answer];
}};
const tokenOf = (id) => withTransaction(pool, async (client) => {{
  const {{ rows }} = await client.query('SELECT channel, external_customer AS customer FROM "order" WHERE id = $1', [id]);
  const consumer = await attachConsumer(client, {{ id, ...rows[0] }});
  return trackingToken("secret", await ensureTrackingLink(client, id, consumer));
}});
const withToken = (token) => ({{ "x-tracking-token": token }});
const get = (token) => call(tracking.GET, withToken(token));
const put = (token, body) => call(preferences.PUT, withToken(token), body);
const link = (token) => call(telegram.POST, withToken(token));
const actorOf = async (role) => (await pool.query("SELECT id FROM panel_user WHERE role = $1", [role])).rows[0]?.id;
const manage = async (method, role, id) => call(share_[method],
  {{ "x-internal-token": "internal", ...(role ? {{ "x-actor-id": await actorOf(role) }} : {{}}) }}, undefined, {{ order_id: id }});
const move = (id, to) => transitionOrder(pool, id, to, {{ actor: {{ type: "system", id: "s" }}, channel: "rappi" }});
{body}
""",
        {
            "DATABASE_URL": url, "TRACKING_LINK_SECRET": "secret", "TENANT_SLUG": "demo",
            "TRACKING_BASE_URL": "http://track.localhost", "MERCHANT_NAME": "Pizzería Uno",
            "MEDUSA_INTERNAL_TOKEN": "internal",
            "NOTIFICATIONS_GATEWAY_URL": gateway_url, "NOTIFICATIONS_GATEWAY_TOKEN": "token",
        },
    )


async def prepare(connection, *channels: str, orders: tuple[str, ...] = ("one",)) -> None:
    tenant = DispatchTenant(connection, "", None)  # type: ignore[arg-type]
    for order_id in orders:
        await tenant.order(order_id, **ANA)
    await connection.execute("UPDATE notification_channel SET is_enabled = false")
    await tenant.enable(*channels)


async def test_preferences_are_replaced_and_belong_to_the_consumer(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await prepare(connection, "email", "sms", orders=("one", "two"))
        await connection.execute("""UPDATE "order" SET external_customer = '{"email":"b@example.com"}' WHERE id = 'two'""")
        first = {CREATED: ["sms", "email"], CHANGED: []}
        second = {CANCELLED: ["email"]}
        saved, read, other, replaced, final = run(url, f"""
const one = await tokenOf("one"), two = await tokenOf("two");
await move("one", "IN_TRANSIT"); await move("two", "IN_TRANSIT");
emit([await put(one, {json.dumps(first)}), await get(one), await get(two),
      await put(one, {json.dumps(second)}), await get(one)]);""")
        assert saved == [200, first]
        assert_schema(ref("Preferences"), saved[1])
        assert_schema(ref("Tracking"), read[1])
        assert read[1]["preferences"] == first
        assert other[1]["preferences"] == {}
        assert replaced == [200, second] and final[1]["preferences"] == second


async def test_invalid_preferences_change_nothing(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await prepare(connection, "email", "telegram")
        cases = [
            {CHANGED: ["sms"]}, {CHANGED: ["telegram"]}, {CHANGED: ["email", "sms"]},
            {CHANGED: ["email", "email"]}, {CHANGED: ["fax"]}, {CHANGED: "email"},
            {CHANGED: None}, {"ingestion.failed": ["email"]}, {"__proto__x": []}, [], None, "x",
        ]
        *answers, final = run(url, f"""
const one = await tokenOf("one"); await move("one", "IN_TRANSIT");
await put(one, {json.dumps({CANCELLED: ["email"]})});
const out = [];
for (const body of {json.dumps(cases)}) out.push(await put(one, body));
emit([...out, await get(one)]);""")
        assert [status for status, _ in answers] == [422] * len(cases)
        for _, body in answers:
            assert_schema(ref("Error"), body)
        assert [body["code"] for _, body in answers[:3]] == ["CHANNEL_NOT_AVAILABLE"] * 3
        assert final[1]["preferences"] == {CANCELLED: ["email"]}


async def test_a_saved_channel_that_is_gone_can_stay(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await prepare(connection, "email", "sms")
        answers = run(url, f"""
const one = await tokenOf("one");
await put(one, {json.dumps({CANCELLED: ["sms"]})});
await pool.query("UPDATE notification_channel SET is_enabled = false WHERE channel = 'sms'");
emit([await put(one, {json.dumps({CANCELLED: ["sms"], CHANGED: []})}),
      await put(one, {json.dumps({CANCELLED: ["sms"], CHANGED: ["sms"]})})]);""")
        assert [status for status, _ in answers] == [200, 422]


async def test_tenants_are_independent(postgres_container) -> None:
    async with (
        tenant_database(postgres_container) as (connection, url),
        tenant_database(postgres_container) as (other, other_url),
    ):
        await prepare(connection, "email")
        await prepare(other, "email")
        token = run(url, 'emit(await tokenOf("one"));')
        other_token = run(other_url, 'await move("one", "IN_TRANSIT"); emit(await tokenOf("one"));')
        assert run(url, f"emit(await put({json.dumps(token)}, {json.dumps({CHANGED: []})}));")[0] == 200
        rejected, seen = run(other_url, f"""
emit([await put({json.dumps(token)}, {json.dumps({CHANGED: []})}),
      await get({json.dumps(other_token)})]);""")
        assert rejected[0] == 410
        assert seen[1]["preferences"] == {}


async def test_an_unusable_link_cannot_change_anything(postgres_container, link_gateway) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await prepare(connection, "email", "telegram")
        answers = run(url, """
const one = await tokenOf("one");
await pool.query("UPDATE tracking_link SET revoked_at = now()");
emit([await put(one, {}), await put("x", {}), await link(one), await link("")]);""", link_gateway.url)
        assert [status for status, _ in answers] == [410] * 4
        assert all(body == answers[0][1] for _, body in answers)
        assert link_gateway.calls == []


async def test_events_follow_the_saved_preferences(postgres_container) -> None:
    """The scenarios of the user story, with the real dispatcher."""
    gateway = DispatchGateway()
    async with tenant_database(postgres_container) as (connection, url):
        tenant = DispatchTenant(connection, url, gateway)
        await prepare(connection, "email", "sms", orders=("one", "two", "three"))
        token = run(url, 'emit(await tokenOf("one"));')
        saved = run(url, f"""
emit(await put({json.dumps(token)}, {json.dumps({CHANGED: ["sms"], CANCELLED: []})}));""")
        assert saved[0] == 200
        tenant.run("""
await move("one", "IN_TRANSIT"); await move("two", "CANCELLED"); await wakeDispatcher(pool); await dispatch(); emit(1);""")
        rows = {row["order_id"]: row for row in await tenant.rows()}
        assert [item["channel"] for item in gateway.deliveries] == ["sms"]
        assert rows["one"]["channel"] == "sms"
        assert (rows["two"]["status"], rows["two"]["reason"]) == ("disabled", "EVENT_DISABLED")
        # The merchant removes the chosen channel: the default is used.
        await connection.execute(
            "UPDATE notification_channel SET is_enabled = false WHERE channel = 'sms'"
        )
        tenant.run('await move("three", "IN_TRANSIT"); await wakeDispatcher(pool); await dispatch(); emit(1);')
        assert [item["channel"] for item in gateway.deliveries] == ["sms", "email"]
    gateway.server.shutdown()


async def test_the_creation_is_announced_only_if_chosen(postgres_container) -> None:
    gateway = DispatchGateway()
    async with tenant_database(postgres_container) as (connection, url):
        tenant = DispatchTenant(connection, url, gateway)
        await prepare(connection, "email", "sms")
        token = run(url, 'emit(await tokenOf("one"));')
        run(url, f"emit(await put({json.dumps(token)}, {json.dumps({CREATED: ['email', 'sms']})}));")
        await connection.execute(
            "INSERT INTO notification_event (type, dedupe_key, order_id, to_status)"
            " VALUES ('order.created', 'created:one', 'one', 'READY')"
        )
        tenant.run("await dispatch(); emit(1);")
        assert sorted(item["channel"] for item in gateway.deliveries) == ["email", "sms"]
        assert {item["event_type"] for item in gateway.deliveries} == {CREATED}
    gateway.server.shutdown()


async def test_telegram_is_linked_from_the_page(postgres_container, link_gateway) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await prepare(connection, "telegram")

        def needs_linking(answer) -> bool:
            assert_schema(ref("Tracking"), answer[1])
            (channel,) = answer[1]["channels"]
            assert channel["channel"] == "telegram"
            return channel["needs_linking"]

        token = json.dumps(run(url, 'await move("one", "IN_TRANSIT"); emit(await tokenOf("one"));'))
        assert needs_linking(run(url, f"emit(await get({token}));", link_gateway.url))
        assert link_gateway.calls == [], "nobody asked for a link yet"

        created, waiting = run(
            url, f"emit([await link({token}), await get({token})]);", link_gateway.url
        )
        assert created == [201, {"url": "https://t.me/shop_bot?start=abc"}]
        assert needs_linking(waiting)

        link_gateway.linked = True
        linked, saved, again = run(url, f"""
emit([await get({token}), await put({token}, {json.dumps({CHANGED: ["telegram"]})}),
      await link({token})]);""", link_gateway.url)
        assert not needs_linking(linked)
        assert saved[0] == 200
        assert (again[0], again[1]["code"]) == (409, "ALREADY_LINKED")

        # A linked consumer does not need the gateway again.
        calls = len(link_gateway.calls)
        run(url, f"emit(await get({token}));", link_gateway.url)
        assert len(link_gateway.calls) == calls


async def test_telegram_link_failures(postgres_container, link_gateway) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await prepare(connection, "email")
        token = json.dumps(run(url, 'await move("one", "IN_TRANSIT"); emit(await tokenOf("one"));'))
        request = f"emit([await link({token}), await get({token})]);"
        not_configured, _ = run(url, request, link_gateway.url)
        assert (not_configured[0], link_gateway.calls) == (409, [])
        await prepare(connection, "telegram", orders=())
        link_gateway.fails = True
        for gateway_url in (link_gateway.url, "http://127.0.0.1:9/internal/notifications", ""):
            failed, page = run(url, request, gateway_url)
            assert failed[0] == 503 and page[0] == 200
            assert_schema(ref("Error"), failed[1])
        # The page works also if the gateway fails after the link was requested.
        await connection.execute("UPDATE notification_consumer SET telegram_link_requested_at = now()")
        assert run(url, f"emit(await get({token}));", link_gateway.url)[0] == 200
        # The status of an abandoned link is not asked forever.
        link_gateway.fails = False
        await connection.execute(
            "UPDATE notification_consumer SET telegram_link_requested_at = now() - interval '1 hour'"
        )
        link_gateway.calls.clear()
        run(url, f"await get({token}); emit(await get({token}));", link_gateway.url)
        assert len(link_gateway.calls) == 1


async def test_a_chat_that_stops_working_is_forgotten(postgres_container) -> None:
    gateway = DispatchGateway()
    async with tenant_database(postgres_container) as (connection, url):
        tenant = DispatchTenant(connection, url, gateway)
        await prepare(connection, "email", "telegram", orders=("one", "two"))
        token = json.dumps(run(url, 'emit(await tokenOf("one"));'))
        await connection.execute("UPDATE notification_consumer SET telegram_linked_at = now()")
        run(url, f"emit(await put({token}, {json.dumps({CHANGED: ['telegram']})}));")
        gateway.result = {"status": "failed_permanent", "reason": "INVALID_RECIPIENT"}
        tenant.run('await move("one", "IN_TRANSIT"); await wakeDispatcher(pool); emit(1);')
        await tenant.advance(1)
        tenant.run("await dispatch(); emit(1);")
        assert [item["channel"] for item in gateway.deliveries] == ["telegram"]
        assert await connection.fetchval("SELECT telegram_linked_at FROM notification_consumer") is None
        tenant.run('await move("two", "IN_TRANSIT"); await wakeDispatcher(pool); await dispatch(); emit(1);')
        assert gateway.deliveries[-1]["channel"] == "email"
    gateway.server.shutdown()


async def test_the_merchant_shares_and_revokes_the_link(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await prepare(connection, "email", orders=())
        await DispatchTenant(connection, url, None).order("one")  # type: ignore[arg-type]
        for role in ("admin", "write", "read"):
            await connection.execute(
                "INSERT INTO panel_user (email, role, password_hash, must_change_password)"
                " VALUES ($1, $2, 'x', false)",
                f"{role}@example.com", role,
            )
        out = run(url, """
await move("one", "IN_TRANSIT");
const token = (answer) => answer[1].url.split("#")[1];
const out = {};
out.first = await manage("POST", "admin", "one");
out.same = await manage("POST", "write", "one");
out.opens = await get(token(out.first));
out.forbidden = [await manage("POST", "read", "one"), await manage("DELETE", "read", "one"),
                 await manage("POST", null, "one")];
out.still = await get(token(out.first));
out.revoked = [await manage("DELETE", "write", "one"), await manage("DELETE", "admin", "one")];
out.closed = await get(token(out.first));
out.next = await manage("POST", "write", "one");
out.old = await get(token(out.first));
out.opensNext = await get(token(out.next));
out.missing = [await manage("POST", "admin", "nope"), await manage("DELETE", "admin", "nope")];
await move("one", "DELIVERED");
out.expiring = await manage("POST", "admin", "one");
await pool.query("UPDATE tracking_link SET expires_at = now()");
out.expired = await manage("POST", "admin", "one");
emit(out);""")
        operation = INTERNAL["paths"]["/orders/{order_id}/tracking-link"]["post"]
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        for name in ("first", "next", "expiring"):
            assert out[name][0] == 200
            assert_schema(schema, out[name][1], INTERNAL)
        assert out["first"] == out["same"] and out["first"][1]["expires_at"] is None
        assert out["first"][1]["url"].startswith("http://track.localhost/demo#")
        assert [item[0] for item in out["forbidden"]] == [403, 403, 403]
        assert [out[name][0] for name in ("opens", "still", "closed", "old", "opensNext")] == [
            200, 200, 410, 410, 200,
        ]
        assert [item[0] for item in out["revoked"]] == [204, 204]
        assert [item[0] for item in out["missing"]] == [404, 404]
        assert out["expiring"][1]["expires_at"] is not None
        assert (out["expired"][0], out["expired"][1]["code"]) == (410, "LINK_UNAVAILABLE")
