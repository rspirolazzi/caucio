from __future__ import annotations

import pytest


@pytest.mark.integration
@pytest.mark.asyncio
async def test_optional_postgres_container_accepts_connections(postgres_container) -> None:
    import asyncpg

    connection = await asyncpg.connect(
        host=postgres_container.get_container_host_ip(),
        port=postgres_container.get_exposed_port(5432),
        user=postgres_container.username,
        password=postgres_container.password,
        database=postgres_container.dbname,
    )
    try:
        assert await connection.fetchval("SELECT 1") == 1
    finally:
        await connection.close()


@pytest.mark.integration
def test_optional_redis_container_accepts_connections(redis_container) -> None:
    import redis

    client = redis.Redis(
        host=redis_container.get_container_host_ip(),
        port=redis_container.get_exposed_port(6379),
        decode_responses=True,
    )
    assert client.ping() is True
