"""Users of a tenant: the list in its Medusa, and how the platform reads it."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import httpx
import pytest
import respx

from admin_api.core.config import get_settings
from admin_api.domain.operators import OperatorRole
from admin_api.domain.provisioning import PanelUserRole
from admin_api.domain.tenant import TenantStatus
from admin_api.integrations.medusa import MedusaAdapter
from admin_api.integrations.protocols import ExternalRef, IntegrationError, UserSpec
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant
from tests.node_helpers import run_medusa
from tests.operator_helpers import open_session
from tests.tenant_db import tenant_database

USERS = "http://medusa-backend-demo:9000/internal/panel-users"
INSTANCE = ExternalRef("medusa-backend-demo")


def run(url: str, body: str):
    return run_medusa(
        f"""
const base = "api/internal/panel-users";
const FILES = {{
  "": await load(`${{base}}/route.ts`),
  id: await load(`${{base}}/[id]/route.ts`),
  password: await load(`${{base}}/[id]/temporary-password/route.ts`),
  change: await load(`${{base}}/change-password/route.ts`),
}};
const pool = database(process.env.DATABASE_URL);
const call = async (method, {{ route = "", id, headers = {{ "x-internal-token": "internal" }}, body }} = {{}}) => {{
  const out = {{ status: 200, body: null }};
  const res = {{ status(c) {{ out.status = c; return res; }}, json(b) {{ out.body = b; return res; }}, end() {{ return res; }} }};
  await FILES[route][method]({{ headers, body, params: {{ id }} }}, res);
  return out;
}};
const PASSWORD = "Temporary-1234";
const create = (email, role = "write", password = PASSWORD) => call("POST", {{ body: {{ email, role, password }} }});
const change = (email, current_password, new_password = "Another-secret-1") =>
  call("POST", {{ route: "change", body: {{ email, current_password, new_password }} }});
const code = ({{ status, body }}) => [status, body?.code ?? null];
{body}
""",
        {"DATABASE_URL": url, "MEDUSA_INTERNAL_TOKEN": "internal"},
    )


@pytest.mark.integration
async def test_the_list_of_medusa(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(
            """INSERT INTO panel_user
                   (email, role, password_hash, must_change_password, created_at,
                    password_expires_at, revoked_at)
               VALUES ('active@x.test', 'admin', 'hash-1', false, '2026-01-01', NULL, NULL),
                      ('new@x.test', 'write', 'hash-2', true, '2026-01-02', '2026-01-09', NULL),
                      ('gone@x.test', 'read', 'hash-3', true, '2026-01-03', NULL, '2026-01-04')"""
        )
        listed, rejected = run(url, """
emit([await call("GET"), await call("GET", { headers: {} })]);""")
    assert rejected["status"] == 401 and "users" not in rejected["body"]
    assert listed["status"] == 200
    assert "hash" not in json.dumps(listed) and "password_hash" not in json.dumps(listed)
    items = listed["body"]["users"]
    assert [(item["email"], item["role"], item["status"]) for item in items] == [
        ("active@x.test", "admin", "active"),
        ("new@x.test", "write", "pending"),
        ("gone@x.test", "read", "revoked"),
    ]
    assert set(items[0]) == {
        "id", "email", "role", "status", "password_expires_at", "created_at", "revoked_at",
    }
    assert items[0]["password_expires_at"] is None and items[0]["revoked_at"] is None
    assert items[1]["password_expires_at"].startswith("2026-01-")
    assert items[2]["revoked_at"].startswith("2026-01-")


@pytest.mark.integration
async def test_create_up_to_the_limit_and_recover_a_revoked_one(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run(url, """
const ana = await create(" Ana@X.test ", "admin");
const repeated = await create("ana@x.test");
const bea = await create("bea@x.test");
await create("carla@x.test");
const full = await create("dora@x.test");
const full_and_repeated = await create("bea@x.test");
const revoked = await call("DELETE", { route: "id", id: bea.body.id });
const list = async () => (await call("GET")).body.users;
const first = (await list()).find((user) => user.id === bea.body.id);
const again = await call("DELETE", { route: "id", id: bea.body.id });
const second = (await list()).find((user) => user.id === bea.body.id);
const dora = await create("dora@x.test");
const no_room = await create("bea@x.test");
await call("DELETE", { route: "id", id: dora.body.id });
const recovered = await create("bea@x.test", "read", "Recovered-1234");
emit({ ana, repeated: code(repeated), bea: bea.body, full: code(full), full_and_repeated: code(full_and_repeated),
  revoked: revoked.status, again: again.status, first, second, no_room: code(no_room), recovered,
  old_password: code(await change("bea@x.test", PASSWORD)),
  new_password: code(await change("bea@x.test", "Recovered-1234")), list: await list() });""")
    ana = out["ana"]["body"]
    assert out["ana"]["status"] == 201
    assert (ana["email"], ana["role"], ana["status"]) == ("ana@x.test", "admin", "pending")
    expires, created = (
        datetime.fromisoformat(ana[field]) for field in ("password_expires_at", "created_at")
    )
    assert abs(expires - created - timedelta(days=7)) < timedelta(seconds=5)
    assert out["repeated"] == out["full_and_repeated"] == [409, "USER_ALREADY_EXISTS"]
    assert out["full"] == out["no_room"] == [409, "MAX_USERS_REACHED"]
    assert (out["revoked"], out["again"]) == (204, 204)
    assert out["first"]["status"] == "revoked" and out["first"] == out["second"]
    recovered = out["recovered"]["body"]
    assert out["recovered"]["status"] == 201
    assert (recovered["id"], recovered["created_at"]) == (out["bea"]["id"], out["bea"]["created_at"])
    assert (recovered["role"], recovered["status"], recovered["revoked_at"]) == (
        "read", "pending", None,
    )
    assert out["old_password"] == [401, "INVALID_CREDENTIALS"]
    assert out["new_password"] == [204, None]
    assert len(out["list"]) == 4


@pytest.mark.integration
async def test_change_a_role(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run(url, """
const { body: user } = await create("ana@x.test", "write");
const role = (id, role, expected_role) => call("PATCH", { route: "id", id, body: { role, expected_role } });
const changed = await role(user.id, "admin", "write");
const repeated = await role(user.id, "admin", "write");
const stale = await role(user.id, "read", "write");
const missing = await role("00000000-0000-4000-8000-000000000000", "read", "write");
const no_uuid = await role("ana@x.test", "read", "write");
const no_role = await role(user.id, "owner", "write");
await call("DELETE", { route: "id", id: user.id });
const revoked = await role(user.id, "read", "admin");
emit({ changed, repeated: repeated.status,
  errors: [stale, missing, no_uuid, no_role, revoked].map(code) });""")
    assert (out["changed"]["status"], out["changed"]["body"]["role"], out["repeated"]) == (
        200, "admin", 200,
    )
    assert out["errors"] == [
        [409, "STALE_DATA"], [404, "PANEL_USER_NOT_FOUND"], [404, "PANEL_USER_NOT_FOUND"],
        [422, "INVALID_PANEL_USER"], [404, "PANEL_USER_NOT_FOUND"],
    ]


@pytest.mark.integration
async def test_a_temporary_password_is_replaced_and_changed(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        out = run(url, """
const { body: { id } } = await create("ana@x.test");
const reset = await call("PUT", { route: "password", id, body: { password: "Replaced-12345" } });
const rejected = [await change("ana@x.test", PASSWORD), await change("nobody@x.test", PASSWORD)];
await pool.query("UPDATE panel_user SET password_expires_at = now() - interval '1 second'");
rejected.push(await change("ana@x.test", "Replaced-12345"));
await pool.query("UPDATE panel_user SET password_expires_at = now() + interval '1 day', revoked_at = now()");
rejected.push(await change("ana@x.test", "Replaced-12345"));
const reset_revoked = await call("PUT", { route: "password", id, body: { password: "Replaced-12345" } });
await pool.query("UPDATE panel_user SET revoked_at = NULL");
const invalid = [
  await change("ana@x.test", "Replaced-12345", "short"),
  await change("ana@x.test", "Replaced-12345", "x".repeat(129)),
  await change("ana@x.test", "Replaced-12345", "Replaced-12345"),
];
const changed = await change("ANA@x.test", "Replaced-12345");
const [user] = (await call("GET")).body.users;
const later = await change("ana@x.test", "Another-secret-1", "One-more-secret");
emit({ reset, rejected, reset_revoked: code(reset_revoked), invalid: invalid.map(code),
  changed: changed.status, user, later: later.status });""")
        stored = await connection.fetchval("SELECT password_hash FROM panel_user")
    assert (out["reset"]["status"], out["reset"]["body"]["status"]) == (200, "pending")
    # Nothing tells one rejection from another.
    assert [item == out["rejected"][0] for item in out["rejected"]] == [True] * 4
    assert (out["rejected"][0]["status"], out["rejected"][0]["body"]["code"]) == (
        401, "INVALID_CREDENTIALS",
    )
    assert out["reset_revoked"] == [404, "PANEL_USER_NOT_FOUND"]
    assert out["invalid"] == [[422, "INVALID_PANEL_USER"]] * 3
    assert (out["changed"], out["later"]) == (204, 204)
    assert (out["user"]["status"], out["user"]["password_expires_at"]) == ("active", None)
    assert stored.startswith("scrypt$") and "One-more-secret" not in stored


@pytest.mark.integration
async def test_what_the_routes_reject(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        # The format of older versions, with a password that nobody received.
        await connection.execute(
            "INSERT INTO panel_user (email, role, password_hash) VALUES ('old@x.test', 'read', 'aa:bb')"
        )
        out = run(url, """
const good = { email: "ana@x.test", role: "read", password: PASSWORD };
const bodies = [undefined, [], { ...good, must_change_password: false }, { ...good, email: "ana" },
  { ...good, email: `${"a".repeat(250)}@x.test` }, { ...good, email: `a${String.fromCharCode(0)}@x.test` },
  { ...good, role: "owner" }, { ...good, password: "short" }, { ...good, password: 123456789012 }];
const invalid = [];
for (const body of bodies) invalid.push(code(await call("POST", { body })));
const id = "00000000-0000-4000-8000-000000000000", headers = { "x-internal-token": "other" };
const outside = [];
for (const [method, route] of [["POST", ""], ["PATCH", "id"], ["DELETE", "id"], ["PUT", "password"], ["POST", "change"]])
  outside.push(code(await call(method, { route, id, headers, body: good })));
emit({ invalid, outside, missing: code(await call("DELETE", { route: "id", id })),
  old: code(await change("old@x.test", "anything")), users: (await call("GET")).body.users.length });""")
    assert out["invalid"] == [[422, "INVALID_PANEL_USER"]] * 9
    assert out["outside"] == [[401, "UNAUTHORIZED"]] * 5
    assert out["missing"] == [404, "PANEL_USER_NOT_FOUND"]
    assert out["old"] == [401, "INVALID_CREDENTIALS"]
    assert out["users"] == 1


# --- The adapter


@pytest.fixture
def medusa() -> MedusaAdapter:
    return MedusaAdapter(get_settings(), docker_runtime=None)


@respx.mock
async def test_the_adapter_sends_the_token_of_the_tenant(medusa) -> None:
    route = respx.get(USERS).respond(200, json={"users": [{"id": "1"}]})
    assert await medusa.list_panel_users(INSTANCE, internal_token="t") == [{"id": "1"}]
    assert route.calls.last.request.headers["x-internal-token"] == "t"


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (httpx.Response(404, text="Cannot GET /internal/panel-users"), "MEDUSA_OUTDATED"),
        (httpx.Response(500), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(401, json={"code": "UNAUTHORIZED"}), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(200, text="<html>"), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(200, json=[]), "MEDUSA_UNAVAILABLE"),
        (httpx.ConnectError("down"), "MEDUSA_UNAVAILABLE"),
    ],
)
@respx.mock
async def test_an_instance_that_does_not_list(medusa, answer, code) -> None:
    respx.get(USERS).mock(side_effect=[answer])
    with pytest.raises(IntegrationError) as exc:
        await medusa.list_panel_users(INSTANCE, internal_token="t")
    assert exc.value.code == code


SAVED = {"id": "7", "email": "ana@x.test", "status": "pending"}
READ = PanelUserRole.READ


@respx.mock
async def test_the_changes_that_the_adapter_sends(medusa) -> None:
    create = respx.post(USERS).respond(201, json=SAVED)
    role = respx.patch(f"{USERS}/7").respond(200, json=SAVED)
    revoke = respx.delete(f"{USERS}/7").respond(204)
    reset = respx.put(f"{USERS}/7/temporary-password").respond(200, json=SAVED)
    options = {"internal_token": "t"}
    assert await medusa.create_panel_user(INSTANCE, "ana@x.test", READ, "pw", **options) == SAVED
    assert await medusa.change_panel_user_role(
        INSTANCE, "7", PanelUserRole.ADMIN, READ, **options
    ) == SAVED
    assert await medusa.revoke_panel_user(INSTANCE, "7", **options) is None
    assert await medusa.set_temporary_password(INSTANCE, "7", "pw", **options) == SAVED
    bodies = [route.calls.last.request.content for route in (create, role, revoke, reset)]
    assert [json.loads(body) if body else None for body in bodies] == [
        {"email": "ana@x.test", "role": "read", "password": "pw"},
        {"role": "admin", "expected_role": "read"}, None, {"password": "pw"},
    ]
    assert all(call.request.headers["x-internal-token"] == "t" for call in respx.calls)


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (httpx.Response(409, json={"code": "MAX_USERS_REACHED", "message": "ana@x.test"}),
         "MAX_USERS_REACHED"),
        (httpx.Response(404, json={"code": "PANEL_USER_NOT_FOUND"}), "PANEL_USER_NOT_FOUND"),
        (httpx.Response(503, json={"code": "TENANT_SUSPENDED"}), "TENANT_SUSPENDED"),
        # Older instances: without the route, or creating with another answer.
        (httpx.Response(404, text="Cannot PATCH"), "MEDUSA_OUTDATED"),
        (httpx.Response(201, json={"id": "7"}), "MEDUSA_OUTDATED"),
        (httpx.Response(422, json={"code": "INVALID_PANEL_USER"}), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(500, text="<html>"), "MEDUSA_UNAVAILABLE"),
        (httpx.Response(500, json=[]), "MEDUSA_UNAVAILABLE"),
        (httpx.ConnectError("down"), "MEDUSA_UNAVAILABLE"),
    ],
)
@respx.mock
async def test_a_change_that_is_not_made(medusa, answer, code) -> None:
    respx.put(f"{USERS}/7/temporary-password").mock(side_effect=[answer])
    with pytest.raises(IntegrationError) as exc:
        await medusa.set_temporary_password(INSTANCE, "7", "pw", internal_token="t")
    assert exc.value.code == code and "ana@x.test" not in str(exc.value)


@respx.mock
async def test_the_provisioning_can_repeat_the_initial_users(medusa) -> None:
    respx.post(USERS).mock(side_effect=[
        httpx.Response(409, json={"code": "USER_ALREADY_EXISTS"}),
        httpx.Response(201, json={**SAVED, "id": "8"}),
    ])
    respx.get(USERS).respond(200, json={"users": [SAVED]})
    reset = respx.put(f"{USERS}/7/temporary-password").respond(200, json=SAVED)
    users = [UserSpec("Ana@X.test", READ), UserSpec("bea@x.test", READ)]
    results = await medusa.ensure_initial_users(INSTANCE, None, users)
    assert [(item.external_id, item.email) for item in results] == [
        ("7", "ana@x.test"), ("8", "bea@x.test"),
    ]
    assert len(json.loads(reset.calls.last.request.content)["password"]) > 30


@respx.mock
async def test_the_cleanup_revokes_the_initial_users(medusa) -> None:
    gone = respx.delete(f"{USERS}/7").respond(404, json={"code": "PANEL_USER_NOT_FOUND"})
    last = respx.delete(f"{USERS}/8").respond(204)
    await medusa.delete_initial_users(INSTANCE, ["7", "8"])
    assert gone.called and last.called


# --- The platform


async def test_a_reader_sees_the_users(
    client, db_session, session_factory, fake_stack, settings
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    _, headers = await open_session(session_factory, role=OperatorRole.READ)
    response = await client.get(f"/admin/tenants/{tenant.id}/users", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["limit"] == 3
    [user] = data["items"]
    assert user.pop("id") and user.pop("created_at") and user.pop("password_expires_at")
    assert user == {
        "email": "admin@cliente-demo.example", "role": "admin", "status": "pending",
        "revoked_at": None,
    }
    detail = await client.get(f"/admin/tenants/{tenant.id}", headers=headers)
    assert "panel_users" not in detail.json()


@pytest.mark.parametrize(
    ("cause", "status", "code"),
    [
        ("MEDUSA_UNAVAILABLE", 503, "TENANT_INSTANCE_UNAVAILABLE"),
        ("MEDUSA_OUTDATED", 409, "TENANT_INSTANCE_OUTDATED"),
    ],
)
async def test_when_the_instance_does_not_answer(
    client, db_session, fake_stack, settings, monkeypatch, cause, status, code
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)

    async def fail(*_args, **_options):
        raise IntegrationError(cause, "internal address")

    monkeypatch.setattr(fake_stack.medusa, "list_panel_users", fail)
    response = await client.get(f"/admin/tenants/{tenant.id}/users", headers=ADMIN_HEADERS)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert "internal address" not in response.text


async def test_before_the_provisioning_ends(client, db_session) -> None:
    tenant = (await intake_tenant(db_session)).tenant
    assert tenant.status == TenantStatus.PROVISIONING
    response = await client.get(f"/admin/tenants/{tenant.id}/users", headers=ADMIN_HEADERS)
    assert (response.status_code, response.json()["code"]) == (409, "INVALID_TENANT_STATUS")
