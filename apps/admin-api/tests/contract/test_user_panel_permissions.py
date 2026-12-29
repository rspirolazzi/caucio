"""Who can call each route of /panel, compared with the contract."""

from __future__ import annotations

import json
import re

import pytest
import yaml

from tests.node_helpers import MEDUSA_SRC, ROOT
from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

PANEL = MEDUSA_SRC / "api" / "panel"
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
ROLES = ("read", "write", "admin")
CONTRACT = yaml.safe_load(
    (ROOT / "specs/007-user-panel/contracts/user-panel.openapi.yaml").read_text("utf-8")
)
# "public" is the login, the only operation without a session.
DECLARED = {
    (method.upper(), path): operation.get("x-minimum-role", "public")
    for path, item in CONTRACT["paths"].items()
    for method, operation in item.items()
    if method.upper() in METHODS
}


def written_routes() -> dict[tuple[str, str], str]:
    """The operations that exist, with the file of each one."""
    found = {}
    for file in PANEL.rglob("route.ts"):
        folder = file.parent.relative_to(PANEL).as_posix()
        path = "/" + re.sub(r"\[(\w+)\]", r"{\1}", folder)
        for method in re.findall(r"export (?:const|async function|function) ([A-Z]+)\b",
                                 file.read_text("utf-8")):
            found[method, path] = file.relative_to(MEDUSA_SRC).as_posix()
    return found


def test_no_route_is_missing_or_unexpected() -> None:
    assert set(written_routes()) == set(DECLARED)
    assert set(DECLARED.values()) <= {"public", "any", *ROLES}


# The real routes, and one of each role with every method.
CHECKS = """
const out = [];
const ids = {};
for (const role of ["read", "write", "admin"]) ids[role] = await person(role);
const newcomer = await person("admin", { temporary: true });
for (const [method, path, minimum, file] of ROUTES) {
  // New ones for each route, because some of them close the session.
  const tokens = {};
  for (const role in ids) tokens[role] = await login(ids[role]);
  const temporary = await login(newcomer);
  const handler = file ? (await load(file))[method]
    : routes.panelRoute(minimum, async ({ res }) => { res.json({}); });
  const ask = async (headers, sent = method) =>
    call(handler, { method: sent, headers: { "x-background-request": "1", ...headers } });
  const answers = {
    nobody: await ask({}), wrong: await ask(bearer("a".repeat(43))),
    internal: await ask({ "x-internal-token": "internal", "x-actor-id": "6a0f4b3e-4a43-4c39-9d0e-0b7a3b1f0c11" }),
    temporary: await ask(bearer(temporary)),
    without_origin: await ask(cookie(tokens.admin, null)),
    other_origin: await ask(cookie(tokens.admin, "http://evil.localhost")),
    same_origin: await ask(cookie(tokens.admin)),
  };
  // The ones that change something end here if they close the session of the person.
  for (const role in tokens) {
    if (!file || minimum !== "any") answers[role] = await ask(bearer(tokens[role]));
  }
  out.push([method, path, minimum, answers]);
}
emit(out);
"""


async def test_every_route_checks_the_session_the_origin_and_the_role(postgres_container) -> None:
    routes = [
        [method, path, DECLARED[method, path], file]
        for (method, path), file in written_routes().items()
        if DECLARED[method, path] != "public"
    ]
    routes += [[method, "/sample", role, None] for role in ("any", *ROLES) for method in METHODS]
    async with tenant_database(postgres_container) as (_connection, url):
        results = run_panel(url, f"const ROUTES = {json.dumps(routes)};" + CHECKS)
    assert len(results) == len(routes)
    for method, path, minimum, answers in results:
        where = f"{method} {path} ({minimum})"
        codes = {
            name: (answer["status"], (answer["body"] or {}).get("code"))
            for name, answer in answers.items()
        }
        for name in ("nobody", "wrong", "internal"):
            assert codes[name] == (401, "UNAUTHORIZED"), where
        if minimum == "any":
            assert codes["temporary"][1] != "PASSWORD_CHANGE_REQUIRED", where
        else:
            assert codes["temporary"] == (403, "PASSWORD_CHANGE_REQUIRED"), where
        for name in ("without_origin", "other_origin"):
            assert (codes[name] == (403, "INVALID_ORIGIN")) is (method != "GET"), where
        assert codes["same_origin"][0] not in (401, 403), where
        for role in ROLES:
            if role in codes:
                allowed = minimum == "any" or ROLES.index(role) >= ROLES.index(minimum)
                assert (codes[role] != (403, "FORBIDDEN")) is allowed, (where, role)
                assert codes[role][0] != 401, (where, role)
        for answer in answers.values():
            assert answer["headers"]["Cache-Control"] == "no-store", where
        references = [answer["headers"]["X-Correlation-ID"] for answer in answers.values()]
        assert len(set(references)) == len(references), where


async def test_without_the_address_of_the_application_the_web_changes_nothing(
    postgres_container,
) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, """
const token = await login(await person("admin"));
const save = routes.panelRoute("admin", async ({ res }) => { res.json({}); });
const post = async (headers) => code(await call(save, { method: "POST", headers }));
emit([await post(cookie(token, "null")), await post(cookie(token, "")), await post(cookie(token)),
      await post(bearer(token)), sessions.sessionCookie("t")]);""", USER_PANEL_BASE_URL="")
    assert out[:3] == [[403, "INVALID_ORIGIN"]] * 3
    assert out[3] == [200, None]
    assert "Secure" not in out[4]


async def test_the_answer_to_an_error(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, """
const { PanelUserError } = await load("lib/panel-users.ts");
const token = await login(await person("admin"));
const lines = [];
console.error = (line) => lines.push(JSON.parse(line));
const fail = (error) => call(routes.panelRoute("read", async () => { throw error; }), { headers: bearer(token) });
const known = await fail(new PanelUserError(409, "LAST_ADMIN", "x"));
const unknown = await fail(Object.assign(new Error("secret ana@x.test"), { code: "23505", status: 200 }));
emit([known, unknown, lines]);""")
    known, unknown, lines = out
    assert (known["status"], known["body"]) == (409, {"code": "LAST_ADMIN", "message": "x"})
    assert (unknown["status"], unknown["body"]["code"]) == (500, "INTERNAL_ERROR")
    assert lines == [{
        "event": "panel_request_failed", "error": "Error", "code": "23505",
        "reference": unknown["headers"]["X-Correlation-ID"],
    }]


async def test_bodies_and_cursors_are_strict(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        out = run_panel(url, """
const attempt = (read) => { try { return read(); } catch (error) { return [error.status, error.code]; } };
const body = (value) => attempt(() => routes.readPanelBody({ body: value }, "a", "b"));
const raw = (value) => attempt(() => routes.readCursor(Buffer.from(JSON.stringify(value)).toString("base64url")));
const at = (await pool.query(`SELECT ${routes.cursorTime("'2026-02-28 21:00:00.123456-03'::timestamptz")} AS at`)).rows[0].at;
const good = { at, id: "order_01ABC" };
emit({ at, good: attempt(() => routes.readCursor(routes.writeCursor(good))), none: routes.readCursor(undefined) === null,
  body: body({ a: 1, b: null }),
  bad: [body(undefined), body([]), body({ a: 1 }), body({ a: 1, b: 2, c: 3 }), body("x"),
        attempt(() => routes.readCursor("")), attempt(() => routes.readCursor("%%%")), attempt(() => routes.readCursor(["a"])),
        raw([at]), raw([at, 5]), raw([at, "a'b"]), raw([at, ""]), raw(["2026-02-31T00:00:00.000000Z", "a"]),
        raw(["2026-02-28", "a"]), raw({ at, id: "a" }), raw([at, "a".repeat(256)])] });""")
    assert out["at"] == "2026-03-01T00:00:00.123456Z"
    assert out["good"] == {"at": out["at"], "id": "order_01ABC"} and out["none"]
    assert out["body"] == {"a": 1, "b": None}
    assert out["bad"] == [[422, "INVALID_REQUEST"]] * 16


async def test_the_cookie(postgres_container) -> None:
    async with tenant_database(postgres_container) as (_connection, url):
        script = 'emit([sessions.sessionCookie("t"), sessions.sessionCookie(null)]);'
        opened, closed = run_panel(url, script)
        secure = run_panel(url, script, USER_PANEL_BASE_URL="https://app.example.com")[0]
    base = "; Path=/api/demo; Max-Age={}; HttpOnly; SameSite=Strict"
    assert opened == "caucio_panel_session=t" + base.format(30 * 24 * 3600)
    assert closed == "caucio_panel_session=" + base.format(0)
    assert secure == f"{opened}; Secure"
