from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.core.errors import ConflictError
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import SourceConfigStatus
from admin_api.domain.tenant import Tenant
from admin_api.services.ingestion.source_config import enable_channel_source
from admin_api.services.licensing.locks import tenant_lock
from admin_api.services.licensing.resources import count_enabled_sources, source_configs
from tests.helpers import intake_tenant, run_attempt
from tests.platform_db import alembic, platform_url

pytestmark = pytest.mark.integration


@pytest.fixture
async def engines(postgres_container):
    """Two engines, like two workers."""
    url = platform_url(postgres_container)
    items = [create_async_engine(url) for _ in range(2)]
    yield items
    for engine in items:
        await engine.dispose()


async def _hold(engine, tenant_id, entered: asyncio.Event, leave: asyncio.Event) -> None:
    async with tenant_lock(engine, tenant_id):
        entered.set()
        await leave.wait()


async def _is_blocked(event: asyncio.Event) -> bool:
    try:
        await asyncio.wait_for(event.wait(), 0.5)
    except TimeoutError:
        return True
    return False


async def test_same_tenant_waits_and_another_does_not(engines) -> None:
    tenant_id = uuid.uuid4()
    first, second, other = asyncio.Event(), asyncio.Event(), asyncio.Event()
    leave = asyncio.Event()
    leave_other = asyncio.Event()
    leave_other.set()
    holder = asyncio.create_task(_hold(engines[0], tenant_id, first, leave))
    await asyncio.wait_for(first.wait(), 5)
    waiting = asyncio.create_task(_hold(engines[1], tenant_id, second, leave_other))
    assert await _is_blocked(second)
    await asyncio.wait_for(_hold(engines[1], uuid.uuid4(), other, leave_other), 5)
    leave.set()
    await asyncio.wait_for(asyncio.gather(holder, waiting), 5)
    assert second.is_set()


async def test_released_after_an_error_or_a_cancellation(engines) -> None:
    tenant_id = uuid.uuid4()
    done = asyncio.Event()
    done.set()
    with pytest.raises(RuntimeError, match="boom"):
        async with tenant_lock(engines[0], tenant_id):
            raise RuntimeError("boom")
    await asyncio.wait_for(_hold(engines[1], tenant_id, asyncio.Event(), done), 5)

    entered = asyncio.Event()
    task = asyncio.create_task(_hold(engines[0], tenant_id, entered, asyncio.Event()))
    await asyncio.wait_for(entered.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(_hold(engines[1], tenant_id, asyncio.Event(), done), 5)


async def test_released_when_the_connection_is_lost(engines) -> None:
    tenant_id = uuid.uuid4()
    entered, leave, second, done = (asyncio.Event() for _ in range(4))
    done.set()
    holder = asyncio.create_task(_hold(engines[0], tenant_id, entered, leave))
    await asyncio.wait_for(entered.wait(), 5)
    async with engines[1].connect() as connection:
        await connection.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_locks "
                "WHERE locktype = 'advisory' AND database = "
                "(SELECT oid FROM pg_database WHERE datname = current_database())"
            )
        )
    await asyncio.wait_for(_hold(engines[1], tenant_id, second, done), 5)
    leave.set()
    # The holder has to know that it lost the exclusive access.
    with pytest.raises(Exception):  # noqa: B017, PT011
        await holder
    await asyncio.wait_for(_hold(engines[0], tenant_id, asyncio.Event(), done), 5)


async def test_sqlite_needs_no_lock(engine) -> None:
    async with tenant_lock(engine, uuid.uuid4()):
        pass


async def test_simultaneous_requests_cannot_exceed_the_plan(
    postgres_container, engines, fake_stack, settings
) -> None:
    await asyncio.to_thread(alembic, postgres_container, "upgrade", "head")
    async with async_sessionmaker(engines[0], expire_on_commit=False)() as session:
        result = await intake_tenant(
            session, stack=fake_stack, channels=[Channel.RAPPI, Channel.GLOVO]
        )
        await run_attempt(
            session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
        )
        for config in await source_configs(session, result.tenant.id):
            config.status = SourceConfigStatus.DISABLED
            config.hmac_secret_ref = "saved"
            config.configured_at = utcnow()
        await session.commit()
    fake_stack.state.plans["starter"] = 1
    fake_stack.state.latency_seconds = 0.2  # So that both read before either one writes.

    async def enable(engine, channel) -> None:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            tenant = await session.get_one(Tenant, result.tenant.id)
            await enable_channel_source(
                session, tenant=tenant, channel=channel, stack=fake_stack
            )

    outcomes = await asyncio.gather(
        enable(engines[0], Channel.RAPPI), enable(engines[1], Channel.GLOVO),
        return_exceptions=True,
    )
    assert [type(outcome) for outcome in outcomes if outcome] == [ConflictError], outcomes
    async with async_sessionmaker(engines[0])() as session:
        assert await count_enabled_sources(session, result.tenant.id) == 1
