from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
MIGRATION = (
    ROOT / "apps" / "medusa-tenant" / "src" / "migrations" / "Migration20260101000002.ts"
)


def _migration_sql() -> list[str]:
    source = MIGRATION.read_text(encoding="utf-8").split("async down", 1)[0]
    return re.findall(r"this\.addSql\(\s*`([\s\S]*?)`\s*\)", source)


def test_order_state_migration_structurally_contains_tables_seed_trigger_and_backfill() -> None:
    source = MIGRATION.read_text(encoding="utf-8")
    assert "order_state_catalog_version" in source
    assert "order_state_definition" in source
    assert "order_state_transition" in source
    assert "order_status_history" in source
    assert "trg_order_status_history_immutable" in source
    assert "CREATE UNIQUE INDEX" in source
    assert "INSERT INTO \"order_state_transition\"" in source
    assert "INSERT INTO \"order_status_history\"" in source
    assert "state_catalog_version" in source
    assert "mapping_version" in source
    statements = _migration_sql()
    assert statements
    assert any("prevent_order_status_history_mutation" in item for item in statements)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_order_state_migration_backfills_history_and_blocks_mutation(
    postgres_container,
) -> None:
    import asyncpg

    connection = await asyncpg.connect(
        host=postgres_container.get_container_host_ip(),
        port=postgres_container.get_exposed_port(5432),
        user=postgres_container.username,
        password=postgres_container.password,
        database=postgres_container.dbname,
    )
    try:
        await connection.execute(
            """
            CREATE TABLE order_status (
              code varchar(64) PRIMARY KEY,
              label_key varchar(128) NOT NULL,
              is_terminal boolean NOT NULL,
              sort_order integer NOT NULL
            )
            """
        )
        await connection.execute(
            """
            CREATE TABLE "order" (
              id text PRIMARY KEY,
              channel varchar(64),
              canonical_status varchar(64),
              external_updated_at timestamptz,
              updated_at timestamptz
            )
            """
        )
        await connection.execute(
            """
            INSERT INTO order_status (code, label_key, is_terminal, sort_order) VALUES
              ('CREATED', 'order.status.created', false, 1),
              ('IN_PREPARATION', 'order.status.in_preparation', false, 2),
              ('READY', 'order.status.ready', false, 3),
              ('IN_TRANSIT', 'order.status.in_transit', false, 4),
              ('DELIVERED', 'order.status.delivered', true, 5),
              ('CANCELLED', 'order.status.cancelled', true, 6),
              ('FAILED', 'order.status.failed', true, 7)
            """
        )
        await connection.execute(
            """
            INSERT INTO "order" (id, channel, canonical_status, external_updated_at, updated_at)
            VALUES ('order-1', 'rappi', 'READY', now(), now()),
                   ('order-2', 'pedidosya', 'CREATED', now(), now())
            """
        )
        for statement in _migration_sql():
            await connection.execute(statement)
        versions = await connection.fetchval(
            "SELECT count(*) FROM order_state_catalog_version WHERE is_active"
        )
        definitions = await connection.fetchval(
            "SELECT count(*) FROM order_state_definition WHERE catalog_version = 1"
        )
        edges = await connection.fetchval(
            "SELECT count(*) FROM order_state_transition WHERE catalog_version = 1"
        )
        history = await connection.fetch(
            "SELECT order_id, from_status, to_status, changed_by_type, catalog_version FROM order_status_history ORDER BY order_id"
        )
        assert versions == 1
        assert definitions == 7
        assert edges == 12
        assert [(row["order_id"], row["to_status"]) for row in history] == [
            ("order-1", "READY"),
            ("order-2", "CREATED"),
        ]
        assert all(row["from_status"] is None for row in history)
        assert all(row["changed_by_type"] == "system" for row in history)
        assert all(row["catalog_version"] == 1 for row in history)
        with pytest.raises(asyncpg.PostgresError):
            await connection.execute(
                "UPDATE order_status_history SET to_status = 'FAILED' WHERE order_id = 'order-1'"
            )
        with pytest.raises(asyncpg.PostgresError):
            await connection.execute(
                "DELETE FROM order_status_history WHERE order_id = 'order-1'"
            )
    finally:
        await connection.close()
