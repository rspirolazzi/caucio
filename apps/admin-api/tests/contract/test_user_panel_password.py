"""How a person of a merchant changes the own password."""

from __future__ import annotations

import pytest

from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

CHANGE = """
const { hashPassword, verifyPassword } = await load("lib/passwords.ts");
const { PUT } = await load("api/panel/me/password/route.ts");
const { POST } = await load("api/panel/session/route.ts");
const OLD = "Temporal-23456789", NEW = "una frase nueva y larga";
const id = (await pool.query(
  `INSERT INTO panel_user (email, role, password_hash, password_expires_at)
   VALUES ('ana.perez@comercio.test', 'read', $1, now() + interval '1 day') RETURNING id`, [await hashPassword(OLD)])).rows[0].id;
const token = await login(id);
const change = (current_password, new_password, headers = bearer(token)) =>
  call(PUT, { method: "PUT", headers, body: { current_password, new_password } });
const row = async () => (await pool.query("SELECT * FROM panel_user")).rows[0];
const activity = async () => (await pool.query(
  "SELECT * FROM panel_activity ORDER BY occurred_at, action DESC")).rows;
"""


async def test_the_first_change_ends_the_temporary_password(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, CHANGE + """
const others = [await login(id, "android"), await login(id)];
const answer = await change(OLD, NEW, cookie(token));
const user = await row();
const read = routes.panelRoute("read", async ({ res }) => { res.json(1); });
const enter = async (password) => (await call(POST, { method: "POST", body: { email: "ana.perez@comercio.test", password, client: "android" } })).status;
emit({ answer, checks: [await verifyPassword(NEW, user.password_hash), user.must_change_password, user.password_expires_at],
  open: await Promise.all([token, ...others].map(async (t) => (await call(read, { headers: bearer(t) })).status)),
  enter: [await enter(OLD), await enter(NEW)], activity: await activity(), id });""")
    assert out["answer"]["status"] == 204
    assert out["checks"] == [True, False, None]
    assert out["open"] == [200, 401, 401]
    assert out["enter"] == [401, 200]
    first = out["activity"][0]
    assert (first["action"], first["result"], first["actor_id"]) == (
        "password.changed", "succeeded", out["id"]
    )
    assert first["correlation_id"] == out["answer"]["headers"]["X-Correlation-ID"]
    for secret in ("@", "Temporal", "frase", "scrypt"):
        assert secret not in str(out["activity"])


async def test_a_new_password_that_is_not_accepted(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, CHANGE + """
const before = await row();
const answers = [];
for (const next of ["x".repeat(11), "x".repeat(129), OLD, "ana.perez@comercio.test", " ANA.perez@comercio.test ", 123456789012, null])
  answers.push(code(await change(OLD, next)));
answers.push(code(await change(5, NEW)), code(await change("x".repeat(129), NEW)));
answers.push(code(await call(PUT, { method: "PUT", headers: bearer(token), body: { new_password: NEW } })));
const after = await row();
const limits = [(await change(OLD, "x".repeat(12))).status, (await change("x".repeat(12), "x".repeat(128))).status];
emit([answers, before.password_hash === after.password_hash && after.failed_attempts === 0, limits]);""")
    answers, unchanged, limits = out
    assert answers == [[422, "INVALID_REQUEST"]] * 10
    assert unchanged is True and limits == [204, 204]


async def test_a_wrong_current_password_counts_for_the_lock(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, CHANGE + """
console.warn = () => {};
const answers = [];
for (let n = 0; n < 5; n++) answers.push(code(await change("wrong", NEW)));
const locked = (await row()).locked_until !== null;
const enter = code(await call(POST, { method: "POST", body: { email: "ana.perez@comercio.test", password: OLD, client: "android" } }));
emit([answers, locked, code(await change(OLD, NEW)), enter, (await activity()).map((a) => [a.action, a.result])]);""")
    answers, locked, after, enter, activity = out
    assert answers == [[401, "INVALID_CREDENTIALS"]] * 5 and locked
    assert after == enter == [401, "INVALID_CREDENTIALS"]
    assert activity == [["password.changed", "rejected"]] * 5 + [["account.locked", "succeeded"]]


async def test_another_password_given_meanwhile_wins(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, CHANGE + """
const { setTemporaryPassword } = await load("lib/panel-users.ts");
const [answer] = await Promise.all([change(OLD, NEW), setTemporaryPassword(pool, id, "Otra-23456789abc")]);
const user = await row();
emit([answer.status, await verifyPassword("Otra-23456789abc", user.password_hash), user.must_change_password]);""")
    assert out == [401, True, True]
