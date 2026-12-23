from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
MIGRATION = ROOT / "apps" / "medusa-tenant" / "src" / "migrations" / "Migration20260101000001.ts"


def _migration_sql() -> list[str]:
    source = MIGRATION.read_text(encoding="utf-8").split("async down", 1)[0]
    return re.findall(r"this\.addSql\(\s*`([\s\S]*?)`\s*\)", source)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_order_external_unique_index_update_and_mapping_alert(postgres_container) -> None:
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
            CREATE TABLE "order" (
              id text PRIMARY KEY,
              channel varchar(64),
              raw_status varchar(128),
              canonical_status varchar(64),
              currency_code text NOT NULL DEFAULT 'usd',
              created_at timestamptz NOT NULL DEFAULT now(),
              updated_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        for statement in _migration_sql():
            await connection.execute(statement)

        await connection.execute(
            """
            INSERT INTO "order" (id, channel, raw_status, canonical_status, external_order_id)
            VALUES ('order-1', 'rappi', 'ready', 'READY', 'R-1')
            """
        )
        with pytest.raises(asyncpg.UniqueViolationError):
            await connection.execute(
                """
                INSERT INTO "order" (id, channel, raw_status, canonical_status, external_order_id)
                VALUES ('order-2', 'rappi', 'created', 'CREATED', 'R-1')
                """
            )
        await connection.execute(
            """
            INSERT INTO "order" (id, channel, raw_status, canonical_status, external_order_id)
            VALUES ('order-3', 'pedidosya', 'created', 'CREATED', 'R-1')
            """
        )
        await connection.execute(
            """
            UPDATE "order"
               SET canonical_status = CASE
                 WHEN true THEN COALESCE(canonical_status, 'CREATED')
                 ELSE COALESCE('DELIVERED', canonical_status)
               END,
                   raw_status = 'unknown',
                   status_mapping_missing = true
             WHERE id = 'order-1'
            """
        )
        row = await connection.fetchrow(
            'SELECT canonical_status, raw_status, status_mapping_missing FROM "order" WHERE id = $1',
            "order-1",
        )
        assert row["canonical_status"] == "READY"
        assert row["raw_status"] == "unknown"
        assert row["status_mapping_missing"] is True

        await connection.execute(
            """
            INSERT INTO order_ingestion_alert
              (order_id, channel, external_order_id, event_id, raw_status, canonical_status)
            VALUES ('order-1', 'rappi', 'R-1', 'evt-1', 'unknown', 'READY')
            """
        )
        with pytest.raises(asyncpg.UniqueViolationError):
            await connection.execute(
                """
                INSERT INTO order_ingestion_alert
                  (order_id, channel, external_order_id, event_id, raw_status, canonical_status)
                VALUES ('order-1', 'rappi', 'R-1', 'evt-1', 'unknown', 'READY')
                """
            )
    finally:
        await connection.close()
