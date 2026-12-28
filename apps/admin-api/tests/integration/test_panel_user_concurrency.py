"""Two operators at once, against PostgreSQL."""

from __future__ import annotations

import asyncio
import json

import pytest

from tests.node_helpers import run_medusa
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

SCRIPT = """
const { createPanelUser } = await load("lib/panel-users.ts");
const pool = database(%s);
const create = (email) => createPanelUser(pool, { email, role: "read", password: "Temporary-1234" })
  .then((user) => user.status, (error) => error.code);
emit((await Promise.all(%s.map(create))).sort());
"""


async def _create_at_once(connection, url: str, *emails: str) -> list[str]:
    """Both wait for the same lock, so they surely compete."""
    script = asyncio.to_thread(run_medusa, SCRIPT % (json.dumps(url), json.dumps(emails)))
    async with connection.transaction():
        await connection.execute("LOCK TABLE panel_user IN SHARE ROW EXCLUSIVE MODE")
        running = asyncio.create_task(script)
        for _ in range(300):
            waiting = await connection.fetchval(
                "SELECT count(*) FROM pg_locks"
                " WHERE NOT granted AND relation = 'panel_user'::regclass"
            )
            if waiting == len(emails) or running.done():
                break
            await asyncio.sleep(0.1)
        assert waiting == len(emails), "They did not compete"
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
