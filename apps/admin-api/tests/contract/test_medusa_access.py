"""Access gate of a tenant. The handlers and the gate run on a real tenant database."""

from __future__ import annotations

import json

import pytest

from tests.node_helpers import MEDUSA_SRC, run_medusa
from tests.tenant_db import tenant_database, tenant_statements

pytestmark = pytest.mark.integration

TOKEN = {"x-internal-token": "internal"}
PANEL = {**TOKEN, "x-actor-id": "6a0f4b3e-4a43-4c39-9d0e-0b7a3b1f0c11"}
SESSION = {"cookie": "connect.sid=open"}


def run(url: str, body: str):
    return run_medusa(
        f"""
const pool = database({json.dumps(url)});
const {{ tenantAccessGate }} = await load("lib/tenant-access.ts");
const access = await load("api/internal/access/route.ts");
const respond = async (call) => {{
  const out = {{ status: 200, body: null, passed: false, headers: {{}} }};
  const res = {{ getHeader(n) {{ return out.headers[n]; }}, setHeader(n, v) {{ out.headers[n] = v; }},
                  status(c) {{ out.status = c; return res; }}, json(b) {{ out.body = b; return res; }},
                 type() {{ return res; }}, send(b) {{ out.body = b; return res; }} }};
  await call(res, () => {{ out.passed = true; }});
  return out;
}};
const gate = (method, originalUrl, headers = {{}}, on = pool) =>
  respond((res, next) => tenantAccessGate(on)({{ method, originalUrl, headers }}, res, next));
const put = (body, headers) => respond((res) => access.PUT({{ body, headers }}, res));
const get = (headers) => respond((res) => access.GET({{ headers }}, res));
{body}
""",
        {"DATABASE_URL": url, "MEDUSA_INTERNAL_TOKEN": "internal"},
    )


REQUESTS = [
    # method, path, headers, expected status while suspended (None: goes on to the route)
    ("GET", "/health", {}, None),
    ("GET", "/internal/access", TOKEN, None),
    ("PUT", "/internal/access", TOKEN, None),
    ("GET", "/internal/orders/alerts?limit=1", TOKEN, None),
    ("POST", "/internal/orders", TOKEN, 503),
    ("POST", "/INTERNAL/orders/", TOKEN, 503),
    ("POST", "/internal/panel-users", TOKEN, 503),
    ("GET", "/internal/notifications/channels", PANEL, 403),
    ("POST", "/internal/orders/one/transitions", PANEL, 403),
    ("POST", "/auth/user/emailpass", {}, 403),
    ("GET", "/admin/orders", SESSION, 403),
    ("GET", "/store/products", {}, 403),
    ("GET", "/public/tracking", {"x-tracking-token": "t"}, 404),
    ("GET", "/Public/tracking", {}, 404),
    ("GET", "/publicity", {}, 403),
    ("GET", "/internals", {}, 403),
    ("GET", "/health/other", {}, 403),
    ("GET", "/rbac/roles", SESSION, 403),
    ("OPTIONS", "/admin/orders", {}, None),
]


async def test_every_request_of_a_suspended_tenant(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        calls = json.dumps([list(item[:3]) for item in REQUESTS])
        active, suspended, released = run(url, f"""
const all = async () => {{ const out = []; for (const c of {calls}) out.push(await gate(...c)); return out; }};
const active = await all();
await put({{ suspended: true }}, {json.dumps(TOKEN)});
const suspended = await all();
await put({{ suspended: false }}, {json.dumps(TOKEN)});
emit([active, suspended, await all()]);""")
        assert all(item["passed"] for item in active + released)
        for request, answer in zip(REQUESTS, suspended, strict=True):
            expected = request[3]
            assert answer["passed"] is (expected is None), request
            if expected is None:
                continue
            assert answer["status"] == expected, request
            text = json.dumps(answer["body"]).lower()
            if expected == 404:
                # The consumer cannot tell it from a route that does not exist.
                assert "suspend" not in text and "tenant" not in text
            else:
                assert answer["body"]["code"] == "TENANT_SUSPENDED"
                assert "contact" in text and "pay" not in text and "reason" not in text


async def test_the_merchant_application_of_a_suspended_tenant(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run(url, f"""
const {{ openSession }} = await load("lib/panel-session.ts");
const user = (await pool.query(
  `INSERT INTO panel_user (email, role, password_hash) VALUES ('a@x.test', 'read', 'x') RETURNING id`)).rows[0];
const token = await openSession(pool, user.id, "web");
const cookie = {{ cookie: `other=1; caucio_panel_session=${{token}}` }};
const bearer = {{ authorization: `Bearer ${{token}}` }};
const calls = {{
  cookie: ["GET", "/panel/orders", cookie], bearer: ["GET", "/PANEL/orders/", bearer],
  nobody: ["GET", "/panel/orders"], unknown: ["GET", "/panel/me", {{ authorization: "Bearer x" }}],
  internal: ["GET", "/panel/orders", {json.dumps(TOKEN)}], close: ["DELETE", "/panel/session", cookie],
  login: ["POST", "/panel/session"], encoded: ["GET", "/panel/orders%2Fone", cookie],
}};
const all = async () => {{ const o = {{}}; for (const k in calls) o[k] = await gate(...calls[k]); return o; }};
const active = await all();
await put({{ suspended: true }}, {json.dumps(TOKEN)});
emit([active, await all()]);""")
    active, suspended = out
    assert {name for name, answer in active.items() if not answer["passed"]} == {"encoded"}
    answers = {
        name: (answer["status"], (answer["body"] or {}).get("code"))
        for name, answer in suspended.items() if not answer["passed"]
    }
    assert answers == {
        "cookie": (403, "TENANT_SUSPENDED"),
        "bearer": (403, "TENANT_SUSPENDED"),
        "close": (403, "TENANT_SUSPENDED"),
        "nobody": (401, "UNAUTHORIZED"),
        "unknown": (401, "UNAUTHORIZED"),
        "internal": (401, "UNAUTHORIZED"),
        "encoded": (404, "NOT_FOUND"),
    }
    for answer in [*active.values(), *suspended.values()]:
        assert answer["headers"]["Cache-Control"] == "no-store"
        assert answer["headers"]["X-Correlation-ID"]


async def test_setting_the_access_is_strict_and_repeatable(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        invalid, unauthorized, first, second, read, denied = run(url, f"""
const token = {json.dumps(TOKEN)};
const invalid = [];
for (const body of [undefined, {{}}, {{ suspended: "true" }}, {{ suspended: null }},
                    {{ suspended: true, reason: "x" }}, []]) invalid.push(await put(body, token));
const unauthorized = await put({{ suspended: true }}, {{ "x-internal-token": "wrong" }});
const first = await put({{ suspended: true }}, token);
const second = await put({{ suspended: true }}, token);
emit([invalid, unauthorized, first, second, await get(token), await get({{}})]);""")
        assert [(item["status"], item["body"]["code"]) for item in invalid] == [
            (422, "INVALID_ACCESS")
        ] * 6
        assert unauthorized["status"] == denied["status"] == 401
        assert first["status"] == 200 and first["body"]["suspended"] is True
        assert set(first["body"]) == {"suspended", "updated_at"}
        assert first["body"] == second["body"] == read["body"]
        assert await connection.fetchval("SELECT count(*) FROM tenant_access") == 1


async def test_an_unreadable_state_lets_nothing_through(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        for statement in ("DELETE FROM tenant_access", "DROP TABLE tenant_access"):
            await connection.execute(statement)
            order, health, public = run(url, """
emit([await gate("POST", "/internal/orders"), await gate("GET", "/health"),
      await gate("GET", "/public/tracking")]);""")
            assert (order["passed"], order["status"]) == (False, 503)
            assert (public["passed"], public["status"]) == (False, 503)
            assert health["passed"]


async def test_the_migration_can_be_undone_and_repeated(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _url):
        await connection.execute("UPDATE tenant_access SET suspended = true")
        for statement in tenant_statements(4):
            await connection.execute(statement)
        assert await connection.fetchval("SELECT suspended FROM tenant_access") is True
        for section in ("down", "up"):
            for statement in tenant_statements(4, section):
                await connection.execute(statement)
        assert await connection.fetchval("SELECT suspended FROM tenant_access") is False


def test_the_gate_covers_every_route_and_the_panel_has_its_text() -> None:
    middlewares = (MEDUSA_SRC / "api" / "middlewares.ts").read_text("utf-8")
    assert 'matcher: "/*", middlewares: [tenantAccessGate(pool)]' in middlewares
    text = json.loads((MEDUSA_SRC / "i18n" / "es-AR.json").read_text("utf-8"))[
        "error.TENANT_SUSPENDED"
    ]
    assert "suspendida" in text and "operador" in text and "pago" not in text
