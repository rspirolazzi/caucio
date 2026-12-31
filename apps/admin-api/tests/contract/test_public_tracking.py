from __future__ import annotations

import json

import pytest
import yaml
from jsonschema import Draft202012Validator

from tests.node_helpers import ROOT, run_medusa
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

CONTRACT = yaml.safe_load(
    (ROOT / "specs/004-order-notifications/contracts/public-tracking.openapi.yaml").read_text("utf-8")
)
CUSTOMER = {
    "name": "Ana Pérez", "email": "ana.perez@example.com", "phone": "+5491155550000",
    "address": "Calle Falsa 123",
}


def assert_schema(name: str, payload: dict) -> None:
    Draft202012Validator(
        {"$ref": f"#/components/schemas/{name}", "components": CONTRACT["components"]}
    ).validate(payload)


def run(url: str, body: str):
    return run_medusa(
        f"""
const pool = database({json.dumps(url)});
const {{ GET }} = await load("api/public/tracking/route.ts");
const {{ attachConsumer }} = await load("services/notifications/recipients.ts");
const {{ ensureTrackingLink, trackingToken }} = await load("services/notifications/tracking-links.ts");
const {{ transitionOrder, withTransaction }} = await load("services/order-state-transitions.ts");
const tokenOf = (id, customer) => withTransaction(pool, async (client) => {{
  const consumer = await attachConsumer(client, {{ id, channel: "rappi", customer }});
  return trackingToken("secret", await ensureTrackingLink(client, id, consumer));
}});
const get = async (token) => {{
  let status = 200, body = null; const headers = {{}};
  const res = {{ status(c) {{ status = c; return res; }}, json(b) {{ body = b; return res; }},
                 setHeader(k, v) {{ headers[k] = v; return res; }} }};
  await GET({{ headers: token === undefined ? {{}} : {{ "x-tracking-token": token }}, query: {{}}, params: {{}} }}, res);
  return [status, body, headers];
}};
const move = (id, to) => transitionOrder(pool, id, to, {{ actor: {{ type: "system", id: "s" }}, channel: "rappi" }});
{body}
""",
        {
            "DATABASE_URL": url, "TRACKING_LINK_SECRET": "secret",
            "MERCHANT_NAME": "Pizzería Uno", "NOTIFICATIONS_GATEWAY_URL": "",
        },
    )


async def add_order(connection, order_id: str) -> None:
    await connection.execute(
        """INSERT INTO "order" (id, channel, external_order_id, canonical_status, external_customer)
           VALUES ($1, 'rappi', 'R-' || $1, 'READY', $2::jsonb)""",
        order_id, json.dumps(CUSTOMER),
    )


async def test_the_link_shows_only_its_order_without_personal_data(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await add_order(connection, "one")
        await add_order(connection, "two")
        await connection.execute(
            "INSERT INTO notification_channel (channel, is_configured, is_enabled)"
            " VALUES ('email', true, true), ('telegram', true, true), ('in_app', true, true)"
            " ON CONFLICT (channel) DO UPDATE SET is_configured = true, is_enabled = true"
        )
        status, body, headers = run(url, f"""
await move("one", "IN_TRANSIT"); await move("one", "DELIVERED"); await move("two", "IN_TRANSIT");
emit(await get(await tokenOf("one", {json.dumps(CUSTOMER)})));""")
        assert status == 200
        assert_schema("Tracking", body)
        assert body["merchant_name"] == "Pizzería Uno" and body["order_reference"] == "R-one"
        assert len(body["history"]) == 2 and body["status"] == body["history"][-1]
        assert body["status"]["label"] == "Entregado"
        assert {(c["channel"], c["needs_linking"]) for c in body["channels"]} == {
            ("email", False), ("telegram", True), ("in_app", False),
        }
        assert body["preferences"] == {}
        text = json.dumps(body, ensure_ascii=False)
        assert not [value for value in CUSTOMER.values() if value in text]
        assert "R-two" not in text
        assert headers["Cache-Control"] == "no-store"


async def test_every_unusable_link_gets_the_same_answer(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        for name in ("one", "expired", "revoked", "rotated"):
            await add_order(connection, name)
        results = run(url, """
const token = {};
for (const id of ["one", "expired", "revoked", "rotated"]) {
  await move(id, "IN_TRANSIT");
  token[id] = await tokenOf(id, null);
}
await pool.query("UPDATE tracking_link SET expires_at = now() WHERE order_id = 'expired'");
await pool.query("UPDATE tracking_link SET revoked_at = now() WHERE order_id = 'revoked'");
await pool.query("UPDATE tracking_link SET version = version + 1 WHERE order_id = 'rotated'");
const swapped = token.expired.split(".")[0] + "." + token.one.split(".")[1];
const out = [await get(token.one)];
for (const t of [undefined, "", "x", swapped, token.one + "a", token.expired, token.revoked, token.rotated])
  out.push(await get(t));
emit(out);""")
        assert results[0][0] == 200
        for status, body, _ in results[1:]:
            assert status == 410
            assert_schema("Error", body)
            assert body == results[1][1]


async def test_a_link_does_not_open_in_another_tenant(postgres_container) -> None:
    async with (
        tenant_database(postgres_container) as (connection, url),
        tenant_database(postgres_container) as (_other, other_url),
    ):
        await add_order(connection, "one")
        token = run(url, 'emit(await tokenOf("one", null));')
        assert run(other_url, f"emit(await get({json.dumps(token)}));")[0] == 410


async def test_a_database_failure_does_not_expose_details(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await add_order(connection, "one")
        status, body, _ = run(url, """
const token = await tokenOf("one", null);
await pool.query("ALTER TABLE order_status_history RENAME TO moved");
console.error = () => {};
emit(await get(token));""")
        assert status == 500
        assert_schema("Error", body)
        assert "order_status_history" not in json.dumps(body)


async def test_the_inbox_session_is_for_the_order_of_the_link(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await add_order(connection, "one")
        out = run(url, """
const { POST } = await load("api/public/tracking/inbox-session/route.ts");
const session = { token: "t", application_identifier: "a", api_url: "https://t/novu", socket_url: "https://t/novu" };
const asked = []; let answer = [201, session];
globalThis.fetch = async (url, init) => {
  asked.push([url, init.headers["X-Notifications-Token"], JSON.parse(init.body)]);
  return new Response(JSON.stringify(answer[1]), { status: answer[0] });
};
process.env.NOTIFICATIONS_GATEWAY_URL = "http://gateway";
process.env.NOTIFICATIONS_GATEWAY_TOKEN = "secret-token";
const open = async (token) => {
  let status = 200, body = null;
  const res = { status(c) { status = c; return res; }, json(b) { body = b; return res; }, setHeader() { return res; } };
  // What the browser sends besides the link is ignored.
  await POST({ headers: { "x-tracking-token": token }, body: { id: "two", kind: "merchant" }, query: {}, params: {} }, res);
  return [status, body];
};
await move("one", "IN_TRANSIT");
const token = await tokenOf("one", null);
const out = { ok: await open(token), bad: await open("x") };
answer = [503, { code: "PROVIDER_UNAVAILABLE", message: "m" }];
out.down = await open(token);
await pool.query("UPDATE notification_channel SET is_enabled = false WHERE channel = 'in_app'");
out.off = await open(token);
emit({ ...out, asked });""")
        assert out["ok"][0] == 201 and out["ok"][1]["token"] == "t"
        order = [["http://gateway/inbox-sessions", "secret-token", {"kind": "order", "id": "one"}]]
        # Neither a bad link nor a disabled inbox reaches the gateway.
        assert out["asked"] == order * 2
        assert [out[name][0] for name in ("bad", "down", "off")] == [410, 503, 409]
        for name in ("bad", "down", "off"):
            assert_schema("Error", out[name][1])
        assert "secret-token" not in json.dumps([out["ok"], out["down"]])
