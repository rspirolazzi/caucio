"""Two people who manage the same users at once, against PostgreSQL."""

from __future__ import annotations

import asyncio
import json

import pytest

from tests.node_helpers import run_medusa
from tests.tenant_db import tenant_database
from tests.user_panel import run_panel

pytestmark = pytest.mark.integration

SCRIPT = """
const { createPanelUser } = await load("lib/panel-users.ts");
const pool = database(%s);
const create = (email) => createPanelUser(pool, { email, role: "read", password: "Temporary-1234" })
  .then((user) => user.status, (error) => error.code);
emit((await Promise.all(%s.map(create))).sort());
"""


async def _create_at_once(connection, url: str, *emails: str) -> list[str]:
    script = SCRIPT % (json.dumps(url), json.dumps(emails))
    return await _compete(connection, lambda: run_medusa(script))


async def _compete(connection, run):
    """Runs a script whose two changes wait for the same lock, so they surely compete."""
    script = asyncio.to_thread(run)
    async with connection.transaction():
        await connection.execute("LOCK TABLE panel_user IN SHARE ROW EXCLUSIVE MODE")
        running = asyncio.create_task(script)
        for _ in range(300):
            waiting = await connection.fetchval(
                "SELECT count(*) FROM pg_locks"
                " WHERE NOT granted AND relation = 'panel_user'::regclass"
            )
            if waiting == 2 or running.done():
                break
            await asyncio.sleep(0.1)
        assert waiting == 2, "They did not compete"
    return await running


async def test_two_users_for_the_last_place(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        await connection.execute(
            "INSERT INTO panel_user (email, role, password_hash)"
            " VALUES ('a@x.test', 'admin', 'x'), ('b@x.test', 'read', 'x')"
        )
        out = await _create_at_once(connection, url, "c@x.test", "d@x.test")
        assert out == ["MAX_USERS_REACHED", "pending"]
        assert await connection.fetchval("SELECT count(*) FROM panel_user") == 3


async def test_the_same_user_twice(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        out = await _create_at_once(connection, url, "a@x.test", "a@x.test")
        assert out == ["USER_ALREADY_EXISTS", "pending"]


async def test_the_last_place_from_each_panel(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        token = run_panel(url, """
const boss = await person("admin");
await person("read");
emit(await login(boss));""")
        script = f"const token = {json.dumps(token)};" + """
const { POST } = await load("api/panel/users/route.ts");
const { createPanelUser } = await load("lib/panel-users.ts");
const merchant = call(POST, { method: "POST", headers: bearer(token), body: { email: "c@x.test", role: "read" } })
  .then(({ status, body }) => body.code ?? status);
const operator = createPanelUser(pool, { email: "d@x.test", role: "read", password: "Temporary-1234" })
  .then(() => 201, (error) => error.code);
emit(await Promise.all([merchant, operator]));"""
        out = await _compete(connection, lambda: run_panel(url, script))
        assert sorted(map(str, out)) == ["201", "MAX_USERS_REACHED"]
        assert await connection.fetchval("SELECT count(*) FROM panel_user") == 3


@pytest.mark.parametrize("action", ["revoke", "lower"])
async def test_two_administrators_who_remove_each_other(postgres_container, action) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        people = run_panel(url, """
const [a, b] = [await person("admin"), await person("admin")];
emit({ a, b, ofA: await login(a), ofB: await login(b) });""")
        people["lower"] = action == "lower"
        script = f"const {{ a, b, ofA, ofB, lower }} = {json.dumps(people)};" + """
const { PATCH, DELETE } = await load("api/panel/users/[user_id]/route.ts");
const remove = async (token, user_id) => (await call(lower ? PATCH : DELETE, { method: lower ? "PATCH" : "DELETE",
  headers: bearer(token), params: { user_id }, body: lower ? { role: "read", expected_role: "admin" } : undefined })).status;
emit((await Promise.all([remove(ofA, b), remove(ofB, a)])).sort());"""
        out = await _compete(connection, lambda: run_panel(url, script))
        assert out == [200 if action == "lower" else 204, 409]
        assert await connection.fetchval(
            "SELECT count(*) FROM panel_user WHERE role = 'admin' AND revoked_at IS NULL"
        ) == 1
