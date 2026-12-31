"""Schema of the real channels in a tenant database."""

from __future__ import annotations

import asyncpg
import pytest

from tests.integration.test_user_panel_migration import columns
from tests.tenant_db import tenant_database, tenant_statements

pytestmark = pytest.mark.integration

MOMENT = "timestamp with time zone"
VARCHAR = "character varying"


async def _action(connection, kind: str, key: str, status: str = "pending", order: str = "old"):
    await connection.execute(
        """INSERT INTO channel_action
             (order_id, kind, status, requested_by, requested_by_type, idempotency_key)
           VALUES ($1, $2, $3, 'ana@x.test', 'panel_user', $4)""",
        order,
        kind,
        status,
        key,
    )


async def test_columns(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _url):
        assert await columns(connection, "channel_action") == {
            "id": ("uuid", None, "NO"),
            "order_id": ("text", None, "NO"),
            "kind": (VARCHAR, 16, "NO"),
            "status": (VARCHAR, 16, "NO"),
            "requested_by": (VARCHAR, 255, "NO"),
            "requested_by_type": (VARCHAR, 32, "NO"),
            "idempotency_key": (VARCHAR, 128, "NO"),
            "minutes": ("integer", None, "YES"),
            "reason": (VARCHAR, 64, "YES"),
            "item_ids": ("jsonb", None, "YES"),
            "notified": ("boolean", None, "NO"),
            "attempts": ("integer", None, "NO"),
            "next_attempt_at": (MOMENT, None, "YES"),
            "locked_until": (MOMENT, None, "YES"),
            "expires_at": (MOMENT, None, "YES"),
            "error_code": (VARCHAR, 64, "YES"),
            "created_at": (MOMENT, None, "NO"),
            "finished_at": (MOMENT, None, "YES"),
        }
        assert await columns(connection, "channel_early_event") == {
            "channel": (VARCHAR, 32, "NO"),
            "external_order_id": (VARCHAR, 255, "NO"),
            "event_id": (VARCHAR, 255, "NO"),
            "payload": ("jsonb", None, "NO"),
            "received_at": (MOMENT, None, "NO"),
        }
        # The order of the test format that already existed.
        order = await connection.fetchrow(
            'SELECT channel_contract, respond_by, fulfilment FROM "order" WHERE id = \'old\''
        )
        assert tuple(order) == (None, None, None)


async def test_only_one_decision_at_a_time(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _url):
        await _action(connection, "accept", "1")
        for kind, status in (("reject", "pending"), ("cancel", "sending"), ("accept", "pending")):
            with pytest.raises(asyncpg.UniqueViolationError, match="uq_channel_action_decision"):
                await _action(connection, kind, "2", status)
        await _action(connection, "ready", "3")
        await connection.execute("UPDATE channel_action SET status = 'confirmed'")
        await _action(connection, "cancel", "4")


async def test_ready_and_dispatched_only_once(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _url):
        await _action(connection, "ready", "1", "confirmed")
        with pytest.raises(asyncpg.UniqueViolationError, match="uq_channel_action_notice"):
            await _action(connection, "ready", "2")
        await _action(connection, "dispatched", "3")


async def test_what_the_columns_accept(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _url):
        await _action(connection, "accept", "1", "refused")
        with pytest.raises(asyncpg.UniqueViolationError, match="idempotency_key"):
            await _action(connection, "cancel", "1")
        for kind, status in (("deliver", "pending"), ("accept", "done")):
            with pytest.raises(asyncpg.CheckViolationError):
                await _action(connection, kind, "2", status)
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await _action(connection, "accept", "1", order="other")


async def test_an_early_event_is_kept_once(postgres_container) -> None:
    insert = """INSERT INTO channel_early_event (channel, external_order_id, event_id, payload)
                VALUES ('rappi', '1', $1, '{}')"""
    async with tenant_database(postgres_container) as (connection, _url):
        await connection.execute(insert, "a")
        await connection.execute(insert, "b")
        with pytest.raises(asyncpg.UniqueViolationError):
            await connection.execute(insert, "a")


async def test_down_and_up(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _url):
        await _action(connection, "accept", "1")
        for _ in range(2):  # Repeating it is not an error.
            for statement in tenant_statements(7, "down"):
                await connection.execute(statement)
        assert await columns(connection, "channel_action") == {}
        assert await columns(connection, "channel_early_event") == {}
        assert "channel_contract" not in await columns(connection, "order")
        for _ in range(2):
            for statement in tenant_statements(7):
                await connection.execute(statement)
        await _action(connection, "accept", "1")


async def test_the_notices_about_a_channel(postgres_container) -> None:
    insert = """INSERT INTO notification_event (type, dedupe_key, order_id)
                VALUES ($1::varchar, $1::text || ':' || $2, $3)"""
    of_an_order = ("order.expiring", "order.modified", "channel.action_failed")
    async with tenant_database(postgres_container) as (connection, _url):
        for number, order in enumerate(("old", None)):
            for kind in of_an_order:
                if order:
                    await connection.execute(insert, kind, str(number), order)
                    continue
                with pytest.raises(asyncpg.CheckViolationError):
                    await connection.execute(insert, kind, str(number), order)
        await connection.execute(insert, "channel.credentials_rejected", "x", None)
        with pytest.raises(asyncpg.CheckViolationError):
            await connection.execute(insert, "channel.other", "x", None)
        await connection.execute(insert, "order.created", "kept", "old")
        for statement in tenant_statements(7, "down"):
            await connection.execute(statement)
        types = await connection.fetch("SELECT type FROM notification_event")
        assert [row["type"] for row in types] == ["order.created"]
