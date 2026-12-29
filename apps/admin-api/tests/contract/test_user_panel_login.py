"""How somebody enters the merchant application."""

from __future__ import annotations

import pytest

from tests.tenant_db import tenant_database
from tests.user_panel import ORIGIN, run_panel

pytestmark = pytest.mark.integration

LOGIN = """
const { hashPassword } = await load("lib/passwords.ts");
const { GET: getMe } = await load("api/panel/me/route.ts");
const { POST, DELETE } = await load("api/panel/session/route.ts");
const PASSWORD = "una frase larga";
const HASH = await hashPassword(PASSWORD);
const account = async (email, more = {}) => (await pool.query(
  `INSERT INTO panel_user (email, role, password_hash, must_change_password, password_expires_at, revoked_at, locked_until)
   VALUES ($1, 'write', $2, $3, $4, $5, $6) RETURNING id`,
  [email, HASH, more.temporary ?? false, more.expires ?? null, more.revoked ?? null, more.locked ?? null])).rows[0].id;
const enter = (email, password = PASSWORD, { client = "web", headers = { origin: ORIGIN }, ...more } = {}) =>
  call(POST, { method: "POST", headers, body: { email, password, client, ...more } });
const rows = async (sql) => (await pool.query(sql)).rows;
const past = new Date(Date.now() - 1000), future = new Date(Date.now() + 600_000);
"""


async def test_the_web_receives_a_cookie_and_the_phone_a_token(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        web, phone, me, stored = run_panel(url, LOGIN + """
await account("ana@x.test");
const web = await enter("  ANA@x.test ");
const phone = await enter("ana@x.test", PASSWORD, { client: "android", headers: {} });
const token = web.headers["Set-Cookie"].split(";")[0].split("=")[1];
const me = [await call(getMe, { headers: cookie(token) }), await call(getMe, { headers: bearer(phone.body.token) })];
emit([web, phone, me, await rows("SELECT client FROM panel_session ORDER BY created_at")]);""",
            MERCHANT_NAME="Pizzería Uno")
    assert (web["status"], web["body"]["token"]) == (200, None)
    assert web["body"]["me"].items() >= {
        "email": "ana@x.test", "role": "write", "must_change_password": False,
        "merchant_name": "Pizzería Uno",
    }.items()
    assert set(web["body"]["me"]) == {
        "id", "email", "role", "must_change_password", "merchant_name"
    }
    attributes = web["headers"]["Set-Cookie"].split("; ")[1:]
    assert attributes == ["Path=/api/demo", "Max-Age=2592000", "HttpOnly", "SameSite=Strict"]
    assert len(phone["body"]["token"]) == 43 and "Set-Cookie" not in phone["headers"]
    assert [answer["body"] for answer in me] == [web["body"]["me"]] * 2
    assert [row["client"] for row in stored] == ["web", "android"]


async def test_every_rejection_is_the_same(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out, sessions, activity, log = run_panel(url, LOGIN + """
const lines = [];
console.warn = (line) => lines.push(line);
await account("ana@x.test");
const revoked = await account("old@x.test", { revoked: past });
const locked = await account("locked@x.test", { locked: future });
const expired = await account("expired@x.test", { temporary: true, expires: past });
const names = { [revoked]: "revoked", [locked]: "locked", [expired]: "expired" };
const post = (body) => call(POST, { method: "POST", headers: { origin: ORIGIN }, body });
const out = {
  password: await enter("ana@x.test", "wrong"), nobody: await enter("nobody@x.test"),
  revoked: await enter("old@x.test"), locked: await enter("locked@x.test"), expired: await enter("expired@x.test"),
  client: await enter("ana@x.test", PASSWORD, { client: "ios" }), more: await enter("ana@x.test", PASSWORD, { more: 1 }),
  long: await enter("ana@x.test", "x".repeat(129)), empty: await post({}), none: await post(undefined),
  number: await post({ email: 1, password: PASSWORD, client: "web" }), zero: await enter("a\\0"),
};
emit([out, (await rows("SELECT 1 FROM panel_session")).length,
  (await rows("SELECT actor_id, action, error_code FROM panel_activity ORDER BY occurred_at"))
    .map((row) => [names[row.actor_id] ?? "ana", row.action, row.error_code]), lines.join()]);""")
    answers = {
        name: (answer["status"], answer["body"], sorted(answer["headers"]))
        for name, answer in out.items()
    }
    expected = (
        401,
        {"code": "INVALID_CREDENTIALS", "message": "The credentials are not valid"},
        ["Cache-Control", "X-Correlation-ID"],
    )
    assert answers == dict.fromkeys(out, expected)
    assert sessions == 0
    # Neither the unknown accounts nor the ones that cannot be locked can fill the table.
    assert activity == [
        ["ana", "session.rejected", "INVALID_CREDENTIALS"],
        ["expired", "session.rejected", "INVALID_CREDENTIALS"],
    ]
    assert log.count("panel_access_rejected") == 3 and "@" not in log


async def test_nginx_answers_the_same_for_an_unknown_merchant(postgres_container) -> None:
    from tests.node_helpers import ROOT

    nginx = (ROOT / "apps/user-panel/nginx.conf").read_text("utf-8")
    async with tenant_database(postgres_container) as (_connection, url):
        login, other = run_panel(url, LOGIN + """
const text = ({ body }) => JSON.stringify(body);
emit([text(await enter("nobody@x.test")), text(await call(getMe))]);""")
    assert f"'{login}'" in nginx and f"'{other}'" in nginx


async def test_an_account_that_does_not_exist_takes_the_same_time(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        times = run_panel(url, LOGIN + """
await account("ana@x.test");
await account("locked@x.test", { locked: future });
const time = async (email) => {
  const all = [];
  for (let n = 0; n < 4; n++) {
    const start = performance.now();
    await enter(email, "wrong");
    all.push(performance.now() - start);
  }
  return Math.min(...all);
};
console.warn = () => {};
emit([await time("ana@x.test"), await time("nobody@x.test"), await time("locked@x.test")]);""")
    assert max(times) < min(times) * 1.6


async def test_the_fifth_failure_locks_for_15_minutes(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, LOGIN + """
console.warn = () => {};
await account("ana@x.test");
const minutes = async () => (await rows(
  "SELECT failed_attempts AS failures, round(extract(epoch FROM locked_until - now()) / 60)::int AS minutes FROM panel_user"))[0];
const fail = async (times) => { for (let n = 0; n < times; n++) await enter("ana@x.test", "wrong"); };
const out = {};
await fail(4);
out.four = await minutes();
out.success = (await enter("ana@x.test")).status;
out.reset = await minutes();
await fail(5);
out.five = await minutes();
out.locked = code(await enter("ana@x.test"));
await fail(3);
out.nothing_counts = await minutes();
await pool.query("UPDATE panel_user SET locked_until = now() - interval '1 second'");
await fail(1);
out.starts_again = await minutes();
out.after = (await enter("ana@x.test")).status;
out.activity = (await rows("SELECT action, count(*)::int AS n FROM panel_activity GROUP BY 1 ORDER BY 1")).map((r) => [r.action, r.n]);
await pool.query("UPDATE panel_user SET failed_attempts = 0");
const answers = await Promise.all(Array.from({ length: 7 }, () => enter("ana@x.test", "wrong")));
out.at_once = answers.map(({ status }) => status);
out.after_all = (await minutes()).minutes;
// The right password starts with the account open, and ends when somebody else locked it.
await pool.query("UPDATE panel_user SET failed_attempts = 0, locked_until = NULL");
const other = await pool.connect();
await other.query("BEGIN");
await other.query("UPDATE panel_user SET locked_until = now() + interval '15 minutes'");
const late = enter("ana@x.test");
const waiting = "SELECT 1 FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'";
while (!(await rows(waiting)).length) await new Promise((resolve) => setTimeout(resolve, 20));
await other.query("COMMIT");
other.release();
out.late = code(await late);
emit(out);""")
    assert out["four"] == {"failures": 4, "minutes": None}
    assert (out["success"], out["reset"]) == (200, {"failures": 0, "minutes": None})
    assert out["five"] == out["nothing_counts"] == {"failures": 0, "minutes": 15}
    assert out["locked"] == [401, "INVALID_CREDENTIALS"]
    assert out["starts_again"] == {"failures": 1, "minutes": None}
    assert out["after"] == 200
    assert out["activity"] == [
        ["account.locked", 1], ["session.created", 2], ["session.rejected", 10]
    ]
    assert out["at_once"] == [401] * 7 and out["after_all"] == 15
    assert out["late"] == [401, "INVALID_CREDENTIALS"]


async def test_a_temporary_password_enters_but_shows_nothing(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        entered, blocked = run_panel(url, LOGIN + """
await account("ana@x.test", { temporary: true, expires: future });
const entered = await enter("ana@x.test", PASSWORD, { client: "android" });
const orders = routes.panelRoute("read", async ({ res }) => { res.json([]); });
emit([entered.body.me.must_change_password, code(await call(orders, { headers: bearer(entered.body.token) }))]);""")
    assert entered is True and blocked == [403, "PASSWORD_CHANGE_REQUIRED"]


async def test_the_suspension_is_only_told_to_who_has_the_password(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, LOGIN + """
await account("ana@x.test");
await pool.query("UPDATE tenant_access SET suspended = true");
const right = await enter("ana@x.test");
emit([code(right), right.headers["Set-Cookie"] ?? null, code(await enter("ana@x.test", "wrong")),
  code(await enter("nobody@x.test")), await rows("SELECT 1 FROM panel_session"),
  (await rows("SELECT error_code FROM panel_activity ORDER BY occurred_at")).map((row) => row.error_code)]);""")
    assert out == [
        [403, "TENANT_SUSPENDED"], None, [401, "INVALID_CREDENTIALS"], [401, "INVALID_CREDENTIALS"],
        [], ["TENANT_SUSPENDED", "INVALID_CREDENTIALS"],
    ]


async def test_the_web_login_needs_the_origin_of_the_application(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, LOGIN + """
await account("ana@x.test");
const from = async (headers, client) => code(await enter("ana@x.test", PASSWORD, { headers, client }));
emit([await from({}), await from({ origin: "http://evil.test" }), await from({ origin: ORIGIN + ".evil.test" }),
      await from({ origin: ORIGIN }), await from({}, "android")]);""")
    assert out == [[403, "INVALID_ORIGIN"]] * 3 + [[200, None]] * 2


async def test_a_session_is_of_one_merchant_and_not_of_an_operator(
    postgres_container, client
) -> None:
    async with (
        tenant_database(postgres_container) as (_one, first),
        tenant_database(postgres_container) as (_two, second),
    ):
        script = LOGIN + """
await account("ana@x.test");
emit((await enter("ana@x.test", PASSWORD, { client: "android" })).body.token);"""
        token = run_panel(first, script)
        run_panel(second, script)
        check = f"""
const {{ GET }} = await load("api/panel/me/route.ts");
emit([code(await call(GET, {{ headers: bearer("{token}") }})), code(await call(GET, {{ headers: cookie("{token}") }}))]);"""
        assert run_panel(first, check) == [[200, None]] * 2
        assert run_panel(second, check) == [[401, "UNAUTHORIZED"]] * 2
    for headers in (
        {"Authorization": f"Bearer {token}", "Origin": ORIGIN},
        {"Cookie": f"caucio_admin_session={token}; caucio_panel_session={token}"},
    ):
        assert (await client.get("/admin/tenants", headers=headers)).status_code == 401


async def test_closing_the_session(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, LOGIN + """
const id = await account("ana@x.test");
const { DELETE: closeAll } = await load("api/panel/sessions/route.ts");
const tokens = [await login(id), await login(id, "android"), await login(id)];
const open = async () => (await Promise.all(tokens.map((t) => call(getMe, { headers: bearer(t) })))).map(({ status }) => status);
const one = await call(DELETE, { method: "DELETE", headers: cookie(tokens[0]) });
const after = await open();
const again = code(await call(DELETE, { method: "DELETE", headers: cookie(tokens[0]) }));
const all = await call(closeAll, { method: "DELETE", headers: bearer(tokens[1]) });
emit({ one, after, again, all: all.status, end: await open(),
  activity: (await rows("SELECT action FROM panel_activity ORDER BY occurred_at")).map((row) => row.action) });""")
    assert out["one"]["status"] == out["all"] == 204
    assert "Max-Age=0" in out["one"]["headers"]["Set-Cookie"]
    assert out["after"] == [401, 200, 200] and out["again"] == [401, "UNAUTHORIZED"]
    assert out["end"] == [401, 401, 401]
    assert out["activity"] == ["session.closed", "session.all_closed"]
