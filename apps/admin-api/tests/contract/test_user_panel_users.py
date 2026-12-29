"""How the administrator of a merchant manages the team."""

from __future__ import annotations

import pytest

from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

TEAM = """
const { GET, POST } = await load("api/panel/users/route.ts");
const { PATCH, DELETE } = await load("api/panel/users/[user_id]/route.ts");
const { POST: RESET } = await load("api/panel/users/[user_id]/temporary-password/route.ts");
const { POST: ENTER } = await load("api/panel/session/route.ts");
const boss = await person("admin");
let token = await login(boss);
const send = (handler, method, id, body) =>
  call(handler, { method, headers: bearer(token), params: { user_id: id }, body });
const list = async () => (await send(GET, "GET")).body;
const add = (email, role = "read") => send(POST, "POST", undefined, { email, role });
const change = (id, role, expected_role) => send(PATCH, "PATCH", id, { role, expected_role });
const revoke = (id) => send(DELETE, "DELETE", id);
const reset = (id) => send(RESET, "POST", id);
const enter = async (email, password) =>
  (await call(ENTER, { method: "POST", body: { email, password, client: "android" } })).status;
const works = async (t) => (await call(routes.panelRoute("read", async ({ res }) => { res.json(1); }), { headers: bearer(t) })).status;
const activity = async () => (await pool.query("SELECT * FROM panel_activity ORDER BY occurred_at")).rows
  .filter((row) => row.action.startsWith("user."));
"""


@pytest.fixture
async def panel(postgres_container):
    async with tenant_database(postgres_container) as (_connection, url):
        yield lambda body: run_panel(url, TEAM + body)


async def test_the_temporary_password_is_seen_only_once(panel) -> None:
    out = panel("""
const made = await add("  Ana@Comercio.test ", "write");
const users = await list();
emit({ made, users, enter: await enter("ana@comercio.test", made.body.temporary_password),
  days: (new Date(made.body.user.password_expires_at) - Date.now()) / 864e5, activity: await activity(), boss });""")
    assert out["made"]["status"] == 201
    user, password = out["made"]["body"]["user"], out["made"]["body"]["temporary_password"]
    assert (user["email"], user["role"], user["status"]) == ("ana@comercio.test", "write", "pending")
    assert len(password) == 16 and 6.9 < out["days"] <= 7
    assert out["enter"] == 200
    assert out["users"]["limit"] == 3 and len(out["users"]["items"]) == 2
    assert password not in str(out["users"]) and "scrypt" not in str(out["users"])
    [entry] = out["activity"]
    assert (entry["actor_id"], entry["target"], entry["action"], entry["result"]) == (
        out["boss"], user["id"], "user.created", "succeeded",
    )
    assert entry["correlation_id"] == out["made"]["headers"]["X-Correlation-ID"]
    assert password not in str(entry) and "@" not in str(entry)


async def test_the_limit_and_who_comes_back(panel) -> None:
    out = panel("""
const ana = (await add("ana@x.test", "admin")).body;
await add("bea@x.test");
const full = code(await add("leo@x.test"));
const repeated = code(await add("ANA@x.test"));
await revoke(ana.user.id);
const back = (await add("ana@x.test", "read")).body;
emit({ full, repeated, back: [back.user.id === ana.user.id, back.user.role, back.user.status, back.user.revoked_at],
  old: await enter("ana@x.test", ana.temporary_password), next: await enter("ana@x.test", back.temporary_password),
  activity: (await activity()).map((a) => [a.action, a.result, a.error_code, a.target !== null]) });""")
    assert out["full"] == [409, "MAX_USERS_REACHED"]
    assert out["repeated"] == [409, "USER_ALREADY_EXISTS"]
    assert out["back"] == [True, "read", "pending", None]
    assert (out["old"], out["next"]) == (401, 200)
    assert out["activity"] == [
        ["user.created", "succeeded", None, True], ["user.created", "succeeded", None, True],
        ["user.created", "rejected", "MAX_USERS_REACHED", False],
        ["user.created", "rejected", "USER_ALREADY_EXISTS", False],
        ["user.revoked", "succeeded", None, True], ["user.created", "succeeded", None, True],
    ]


async def test_another_password_closes_the_sessions(panel) -> None:
    out = panel("""
const ana = await person("write");
const old = await login(ana);
const made = await reset(ana);
emit([made.status, made.body.user.status, await works(old), await enter(made.body.user.email, made.body.temporary_password),
  code(await reset("6a0f4b3e-4a43-4c39-9d0e-0b7a3b1f0c11"))]);""")
    assert out == [200, "pending", 401, 200, [404, "PANEL_USER_NOT_FOUND"]]


async def test_a_role_changes_from_the_one_that_was_seen(panel) -> None:
    out = panel("""
const ana = await person("read");
const first = await change(ana, "write", "read");
const again = await change(ana, "write", "read");
const stale = code(await change(ana, "admin", "read"));
await revoke(ana);
emit([[first.status, first.body.role], [again.status, again.body.role], stale, code(await change(ana, "read", "write")),
  (await revoke(ana)).status, (await activity()).map((a) => [a.action, a.error_code])]);""")
    first, again, stale, gone, repeated, activity = out
    assert first == again == [200, "write"]
    assert stale == [409, "STALE_DATA"] and gone == [404, "PANEL_USER_NOT_FOUND"]
    assert repeated == 204
    # What was repeated changed nothing.
    assert activity == [
        ["user.role_changed", None], ["user.role_changed", "STALE_DATA"], ["user.revoked", None],
        ["user.role_changed", "PANEL_USER_NOT_FOUND"],
    ]


async def test_there_is_always_an_administrator(panel) -> None:
    out = panel("""
const answers = [code(await revoke(boss)), code(await change(boss, "read", "admin"))];
// Somebody who never entered may never do it.
const pending = await person("admin", { temporary: true });
answers.push(code(await revoke(boss)));
const before = await works(token);
await pool.query("UPDATE panel_user SET must_change_password = false WHERE id = $1", [pending]);
answers.push(code(await change(boss, "write", "admin")));
const lowered = code(await send(GET, "GET"));
token = await login(pending);
answers.push(code(await revoke(boss)), code(await revoke(pending)));
// The operator can.
const { revokePanelUser } = await load("lib/panel-users.ts");
await revokePanelUser(pool, pending);
emit({ answers, before, lowered, left: (await pool.query("SELECT count(*)::int AS n FROM panel_user WHERE revoked_at IS NULL")).rows[0].n,
  activity: (await activity()).map((a) => a.result) });""")
    last = [409, "LAST_ADMIN"]
    assert out["answers"] == [last, last, last, [200, None], [204, None], last]
    assert out["before"] == 200 and out["lowered"] == [403, "FORBIDDEN"]
    assert out["left"] == 0
    assert out["activity"] == ["rejected"] * 3 + ["succeeded"] * 2 + ["rejected"]


async def test_wrong_requests(panel) -> None:
    out = panel("""
const bodies = [undefined, {}, { email: "a@x.test" }, { email: "a@x.test", role: "read", password: "x" }];
const values = [["a", "read"], ["a@x.test", "owner"], [5, "read"], ["a b@x.test", "read"], [`${"a".repeat(250)}@x.test`, "read"]];
emit([await Promise.all(bodies.map(async (body) => code(await send(POST, "POST", undefined, body)))),
  await Promise.all(values.map(async ([email, role]) => code(await add(email, role)))),
  code(await change("x", "read", "read")), code(await revoke("1' OR '1'='1")), code(await reset(undefined)),
  code(await change(boss, "read", "owner")), (await activity()).length, (await list()).items.length]);""")
    bodies, values, *ids, role, recorded, users = out
    assert bodies == [[422, "INVALID_REQUEST"]] * 4
    assert values == [[422, "INVALID_PANEL_USER"]] * 5
    assert ids == [[404, "PANEL_USER_NOT_FOUND"]] * 3 and role == [422, "INVALID_PANEL_USER"]
    assert (recorded, users) == (0, 1)
