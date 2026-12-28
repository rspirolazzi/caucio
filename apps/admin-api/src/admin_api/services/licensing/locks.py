from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


def _key(tenant_id: uuid.UUID) -> int:
    return int.from_bytes(tenant_id.bytes[:8], "big", signed=True)


@asynccontextmanager
async def tenant_lock(engine: AsyncEngine, tenant_id: uuid.UUID) -> AsyncIterator[None]:
    """Wait until no other process changes the external services of this tenant.

    The lock belongs to its own connection, so the caller can commit meanwhile. PostgreSQL
    releases it if the process dies. The caller has to read the tenant again once inside.
    SQLite has a single process and needs no lock.
    """
    if engine.dialect.name != "postgresql":
        yield
        return
    async with engine.connect() as connection:
        # Without a transaction: it would stay idle during the calls to other services.
        await connection.execution_options(isolation_level="AUTOCOMMIT")
        parameters = {"key": _key(tenant_id)}
        try:
            await connection.execute(text("SELECT pg_advisory_lock(:key)"), parameters)
            try:
                yield
            finally:
                await connection.execute(text("SELECT pg_advisory_unlock(:key)"), parameters)
        except BaseException:
            # The connection may still hold the lock, so it cannot go back to the pool.
            await connection.invalidate()
            raise
