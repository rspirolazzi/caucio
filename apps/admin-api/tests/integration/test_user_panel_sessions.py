"""How long a session of the merchant application lasts, and what closes it."""

from __future__ import annotations

import hashlib

import pytest

from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

VALID = """
const me = routes.panelRoute("read", async ({ res, session }) => { res.json(session.user); });
const valid = async (token, headers = {}) =>
  (await call(me, { headers: { ...bearer(token), ...headers } })).status === 200;
const age = (column, interval) => pool.query(
  `UPDATE panel_session SET ${column} = now() - $1::interval`, [interval]);
const used = async () => (await pool.query(
  `SELECT extract(epoch FROM now() - last_used_at)::int AS ago FROM panel_session`)).rows[0].ago;
"""


async def test_it_expires_without_use_and_after_30_days(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, VALID + """
const token = await login(await person("read"));
const out = { fresh: await valid(token) };
await age("last_used_at", "6 days 23 hours");
out.automatic = [await valid(token, { "x-background-request": "1" }), await used()];
out.person = [await valid(token), await used()];
await age("last_used_at", "50 seconds");
out.within_a_minute = [await valid(token), await used()];
await age("last_used_at", "7 days");
out.unused = await valid(token);
await age("last_used_at", "0");
await age("expires_at", "1 second");
out.expired = await valid(token);
out.invented = [await valid("x"), await valid("a".repeat(43))];
emit(out);""")
    assert out["fresh"] is True
    assert out["automatic"][0] is True and out["automatic"][1] > 6 * 86400
    assert out["person"][0] is True and out["person"][1] < 5
    assert out["within_a_minute"][0] is True and out["within_a_minute"][1] >= 50
    assert out["unused"] is out["expired"] is False
    assert out["invented"] == [False, False]


async def test_only_the_hash_is_saved(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        token = run_panel(url, 'emit(await login(await person("read"), "android"));')
        row = await connection.fetchrow("SELECT * FROM panel_session")
    assert row["token_hash"] == hashlib.sha256(token.encode()).hexdigest()
    assert token not in str(row) and row["client"] == "android"


async def test_what_closes_each_session(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, VALID + """
const users = await load("lib/panel-users.ts");
const id = async (token) => (await sessions.readSession(pool, token)).id;
const attempt = async (close) => {
  await pool.query("DELETE FROM panel_user");
  const [ana, bea] = [await person("admin"), await person("write")];
  const tokens = { phone: await login(ana, "android"), web: await login(ana), other: await login(bea) };
  await close(ana, tokens);
  // With a temporary password the session still exists, and the row tells which ones are closed.
  const rows = await pool.query("SELECT panel_user_id, client FROM panel_session WHERE revoked_at IS NULL");
  return rows.rows.map((row) => row.panel_user_id === bea ? "other" : row.client === "web" ? "web" : "phone").sort();
};
emit({
  one: await attempt(async (_, t) => sessions.closeSession(pool, await id(t.web))),
  all: await attempt((ana) => sessions.closeUserSessions(pool, ana)),
  the_others: await attempt(async (ana, t) => sessions.closeUserSessions(pool, ana, await id(t.web))),
  revoked: await attempt((ana) => users.revokePanelUser(pool, ana)),
  password: await attempt((ana) => users.setTemporaryPassword(pool, ana, "Temporary-1234")),
  role: await attempt((ana) => users.changeRole(pool, ana, { role: "read", expected: "admin" })),
});""")
    assert out == {
        "one": ["other", "phone"], "all": ["other"], "the_others": ["other", "web"],
        "revoked": ["other"], "password": ["other"], "role": ["other", "phone", "web"],
    }


async def test_a_revoked_user_does_not_recover_its_sessions_or_its_lock(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        out = run_panel(url, VALID + """
const users = await load("lib/panel-users.ts");
const created = await users.createPanelUser(pool, { email: "ana@x.test", role: "read", password: "Temporary-1234" });
await pool.query("UPDATE panel_user SET must_change_password = false, failed_attempts = 4, locked_until = now()");
const token = await login(created.id);
const before = await valid(token);
await users.revokePanelUser(pool, created.id);
const revoked = await valid(token);
await users.createPanelUser(pool, { email: "ana@x.test", role: "read", password: "Temporary-1234" });
await pool.query("UPDATE panel_user SET must_change_password = false");
emit([before, revoked, await valid(token)]);""")
        assert out == [True, False, False]
        lock = "SELECT failed_attempts, locked_until FROM panel_user"
        assert tuple(await connection.fetchrow(lock)) == (0, None)
        run_panel(url, """
const users = await load("lib/panel-users.ts");
await pool.query("UPDATE panel_user SET failed_attempts = 4, locked_until = now()");
const { id } = (await pool.query("SELECT id FROM panel_user")).rows[0];
await users.setTemporaryPassword(pool, id, "Temporary-1234");
emit(null);""")
        assert tuple(await connection.fetchrow(lock)) == (0, None)


async def test_old_sessions_and_activity_are_deleted_every_day(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        user = await connection.fetchval(
            "INSERT INTO panel_user (email, role, password_hash) VALUES ('a@x', 'read', 'x') RETURNING id"
        )
        for name, used, expires, revoked in (
            ("a", 0, -30, None), ("b", 36, -1, None), ("c", 38, -1, None),
            ("d", 0, 29, None), ("e", 0, 31, None), ("f", 0, -9, 31), ("g", 0, -9, 29),
        ):
            await connection.execute(
                """INSERT INTO panel_session
                     (panel_user_id, token_hash, client, last_used_at, expires_at, revoked_at)
                   VALUES ($1, $2, 'web', now() - make_interval(days => $3),
                           now() - make_interval(days => $4), now() - make_interval(days => $5))""",
                user, name * 64, used, expires, revoked,
            )
        for days in (364, 366):
            await connection.execute(
                """INSERT INTO panel_activity (occurred_at, actor_id, action, result, correlation_id)
                   VALUES (now() - make_interval(days => $1), $2, 'session.created', 'succeeded', 'r')""",
                days, user,
            )
        line = run_panel(url, """
const lines = [];
console.log = (line) => lines.push(JSON.parse(line));
await (await load("jobs/notification-retention.ts")).default();
emit(lines[0]);""")
        assert (line["sessions"], line["activity"]) == (3, 1)
        left = await connection.fetch("SELECT token_hash FROM panel_session")
        assert {row[0][0] for row in left} == {"a", "b", "d", "g"}


async def test_passwords_are_calculated_two_at_a_time(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, """
const { generateTemporaryPassword, hashPassword, isAcceptablePassword, verifyPassword } = await load("lib/passwords.ts");
const started = process.hrtime.bigint();
await hashPassword("one");
const single = Number(process.hrtime.bigint() - started);
const finished = [];
const begin = process.hrtime.bigint();
await Promise.all(Array.from({ length: 6 }, async () => {
  await hashPassword("x");
  finished.push(Number(process.hrtime.bigint() - begin) / single);
}));
const stored = await hashPassword("right");
const passwords = Array.from({ length: 200 }, generateTemporaryPassword);
emit({ finished, checks: await Promise.all([verifyPassword("right", stored), verifyPassword("wrong", stored)]),
       passwords, accepted: passwords.every(isAcceptablePassword) });""")
    # In pairs, the last of six takes about three turns. All at once would take about one.
    assert out["finished"][-1] > 1.8 and out["finished"][0] < out["finished"][-1] / 1.8
    assert out["checks"] == [True, False] and out["accepted"]
    from admin_api.services.operators.passwords import TEMPORARY_ALPHABET, TEMPORARY_LENGTH

    assert len(set(out["passwords"])) == 200
    assert {len(password) for password in out["passwords"]} == {TEMPORARY_LENGTH}
    assert set("".join(out["passwords"])) == set(TEMPORARY_ALPHABET)
