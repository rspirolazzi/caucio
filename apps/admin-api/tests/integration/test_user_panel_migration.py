"""Schema of the merchant application in a tenant database."""

from __future__ import annotations

import asyncpg
import pytest

from tests.tenant_db import tenant_database, tenant_statements

pytestmark = pytest.mark.integration

USER = "INSERT INTO panel_user (email, role, password_hash) VALUES ($1, 'admin', 'x') RETURNING id"
ACTIVITY = """INSERT INTO panel_activity (occurred_at, actor_id, action, result, correlation_id)
              VALUES (now() - make_interval(days => $1), gen_random_uuid(), 'session.created', $2, 'r')"""


async def columns(connection, table: str) -> dict[str, tuple]:
    rows = await connection.fetch(
        """SELECT column_name, data_type, character_maximum_length, is_nullable
             FROM information_schema.columns WHERE table_name = $1""",
        table,
    )
    return {row[0]: tuple(row)[1:] for row in rows}


async def indexes(connection) -> dict[str, str]:
    rows = await connection.fetch("SELECT indexname, indexdef FROM pg_indexes")
    return {row[0]: row[1] for row in rows}


async def test_tables_columns_and_indexes(postgres_container) -> None:
    moment = "timestamp with time zone"
    async with tenant_database(postgres_container) as (connection, _url):
        assert await columns(connection, "panel_session") == {
            "id": ("uuid", None, "NO"), "panel_user_id": ("uuid", None, "NO"),
            "token_hash": ("character", 64, "NO"), "client": ("character varying", 16, "NO"),
            "created_at": (moment, None, "NO"), "last_used_at": (moment, None, "NO"),
            "expires_at": (moment, None, "NO"), "revoked_at": (moment, None, "YES"),
        }
        assert await columns(connection, "panel_activity") == {
            "id": ("uuid", None, "NO"), "occurred_at": (moment, None, "NO"),
            "actor_id": ("uuid", None, "NO"), "action": ("character varying", 64, "NO"),
            "target": ("character varying", 128, "YES"), "result": ("character varying", 16, "NO"),
            "error_code": ("character varying", 64, "YES"),
            "correlation_id": ("character varying", 64, "NO"),
        }
        for table, column, expected in (
            ("panel_user", "failed_attempts", ("integer", None, "NO")),
            ("panel_user", "locked_until", (moment, None, "YES")),
            ("panel_user_notification_preference", "sound_enabled", ("boolean", None, "NO")),
            ("notification_delivery", "read_at", (moment, None, "YES")),
            ("order", "channel_status", ("character varying", 64, "YES")),
            ("order", "channel_moved_after_close", ("boolean", None, "NO")),
        ):
            assert (await columns(connection, table))[column] == expected
        found = await indexes(connection)
        for name, definition in {
            "ix_order_recent": "(created_at DESC, id DESC)",
            "ix_order_status_recent": "(canonical_status, created_at DESC)",
            "ix_order_consumer": "(notification_consumer_id)",
            "ix_notification_delivery_notice": "(recipient_id, created_at DESC, id DESC) WHERE",
            "ix_notification_delivery_unread": "(recipient_id) WHERE",
        }.items():
            assert definition in found[name]


async def test_sessions_and_their_user(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _url):
        user = await connection.fetchval(USER, "a@x.test")
        insert = "INSERT INTO panel_session (panel_user_id, token_hash, client) VALUES ($1, $2, $3)"
        await connection.execute(insert, user, "a" * 64, "web")
        with pytest.raises(asyncpg.UniqueViolationError):
            await connection.execute(insert, user, "a" * 64, "android")
        with pytest.raises(asyncpg.CheckViolationError):
            await connection.execute(insert, user, "b" * 64, "ios")
        days = await connection.fetchval("SELECT expires_at - created_at FROM panel_session")
        assert days.days == 30
        await connection.execute("DELETE FROM panel_user")
        assert await connection.fetchval("SELECT count(*) FROM panel_session") == 0


async def test_the_activity_only_accepts_new_rows(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _url):
        with pytest.raises(asyncpg.CheckViolationError):
            await connection.execute(ACTIVITY, 0, "maybe")
        await connection.execute(ACTIVITY, 364, "succeeded")
        for change in ("UPDATE panel_activity SET result = 'failed'", "DELETE FROM panel_activity"):
            with pytest.raises(asyncpg.RaiseError, match="only accepts new rows"):
                await connection.execute(change)
        await connection.execute(ACTIVITY, 366, "succeeded")
        with pytest.raises(asyncpg.RaiseError):
            await connection.execute(
                "UPDATE panel_activity SET result = 'failed' WHERE occurred_at < now() - interval '1 year'"
            )
        old = "DELETE FROM panel_activity WHERE occurred_at < now() - interval '365 days'"
        assert await connection.execute(old) == "DELETE 1"


async def test_waiting_notices_are_delivered_and_it_can_be_repeated(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _url):
        event = await connection.fetchval(
            """INSERT INTO notification_event (type, dedupe_key, order_id)
               VALUES ('order.created', 'one', 'old') RETURNING id"""
        )
        rows = {
            "merchant in_app pending": "delivered", "merchant in_app failed": "failed",
            "merchant email pending": "pending", "consumer in_app pending": "pending",
        }
        for number, name in enumerate(rows):
            kind, channel, status = name.split()
            await connection.execute(
                """INSERT INTO notification_delivery
                     (event_id, recipient_type, recipient_id, channel, status, expires_at, reason)
                   VALUES ($1, $2, $3, $4, $5, now(), $6)""",
                event, kind, str(number), channel, status, name,
            )
        for section in ("down", "up", "up"):
            for statement in tenant_statements(6, section):
                await connection.execute(statement)
            if section == "down":
                assert await columns(connection, "panel_session") == {}
                assert "read_at" not in await columns(connection, "notification_delivery")
                assert "ix_order_recent" not in await indexes(connection)
        saved = await connection.fetch("SELECT reason, status, read_at FROM notification_delivery")
        assert {row["reason"]: row["status"] for row in saved} == rows
        assert all(row["read_at"] is None for row in saved)
