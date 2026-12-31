"""PostgreSQL databases with the schema of a tenant."""

from __future__ import annotations

import re
import uuid
from contextlib import asynccontextmanager

from tests.node_helpers import ROOT

MIGRATIONS = ROOT / "apps" / "medusa-tenant" / "src" / "migrations"

# Only the columns of Medusa's own tables that the tenant migrations touch.
MEDUSA_TABLES = """
CREATE TABLE "order" (id text PRIMARY KEY, external_updated_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz, metadata jsonb);
CREATE TABLE "user" (id text PRIMARY KEY);
"""


def tenant_statements(number: int, section: str = "up") -> list[str]:
    source = (MIGRATIONS / f"Migration2026010100000{number}.ts").read_text(encoding="utf-8")
    up, down = source.split("async down", 1)
    return re.findall(r"this\.addSql\(\s*`([\s\S]*?)`\s*\)", up if section == "up" else down)


@asynccontextmanager
async def tenant_database(postgres_container):
    """A database with an order that predates the notifications migration."""
    import asyncpg

    credentials = {
        "host": postgres_container.get_container_host_ip(),
        "port": int(postgres_container.get_exposed_port(5432)),
        "user": postgres_container.username,
        "password": postgres_container.password,
    }
    name = f"tenant_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(**credentials, database=postgres_container.dbname)
    await admin.execute(f'CREATE DATABASE "{name}"')
    connection = await asyncpg.connect(**credentials, database=name)
    connection_url = (
        f"postgresql://{credentials['user']}:{credentials['password']}"
        f"@{credentials['host']}:{credentials['port']}/{name}"
    )
    try:
        await connection.execute(MEDUSA_TABLES)
        for number in (0, 1):
            for statement in tenant_statements(number):
                await connection.execute(statement)
        await connection.execute(
            """INSERT INTO "order" (id, channel, canonical_status) VALUES ('old', 'rappi', 'READY')"""
        )
        for number in (2, 3, 4, 5, 6, 7):
            for statement in tenant_statements(number):
                await connection.execute(statement)
        yield connection, connection_url
    finally:
        await connection.close()
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()
