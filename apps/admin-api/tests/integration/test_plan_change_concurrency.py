from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.core.errors import ConflictError
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import SourceConfigStatus
from admin_api.domain.tenant import Tenant
from admin_api.services.ingestion.source_config import enable_channel_source
from admin_api.services.licensing.plan_change import change_tenant_plan
from admin_api.services.licensing.resources import count_enabled_sources, source_configs
from tests.helpers import intake_tenant, run_attempt
from tests.platform_db import alembic, platform_url

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("first", ["enable", "downgrade"])
async def test_never_above_the_limit(postgres_container, fake_stack, settings, first) -> None:
    """With 2 channels, either the third one or the plan of 2 channels, but not both."""
    await asyncio.to_thread(alembic, postgres_container, "upgrade", "head")
    # Two engines, like two processes.
    engines = [create_async_engine(platform_url(postgres_container)) for _ in range(2)]
    try:
        async with async_sessionmaker(engines[0], expire_on_commit=False)() as session:
            result = await intake_tenant(
                session, stack=fake_stack, plan_code="pro", name=f"Demo {first}",
                channels=[Channel.RAPPI, Channel.GLOVO, Channel.PEDIDOSYA],
            )
            await run_attempt(
                session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
            )
            for config in await source_configs(session, result.tenant.id):
                config.hmac_secret_ref = "saved"
                config.configured_at = utcnow()
                config.status = (
                    SourceConfigStatus.DISABLED
                    if config.channel == Channel.GLOVO
                    else SourceConfigStatus.CONFIGURED
                )
            await session.commit()
        fake_stack.state.latency_seconds = 0.2  # So that they overlap.

        async def enable() -> None:
            async with async_sessionmaker(engines[0], expire_on_commit=False)() as session:
                await enable_channel_source(
                    session,
                    tenant=await session.get_one(Tenant, result.tenant.id),
                    channel=Channel.GLOVO,
                    stack=fake_stack,
                )

        async def downgrade() -> None:
            async with async_sessionmaker(engines[1], expire_on_commit=False)() as session:
                await change_tenant_plan(
                    session, tenant_id=result.tenant.id, plan_code="starter", actor="operator",
                    stack=fake_stack,
                )

        async def first_has_the_row() -> None:
            """Not a fixed time: on a busy machine the second one could arrive before."""
            query = select(Tenant.id).where(Tenant.id == result.tenant.id)
            async with engines[1].connect() as connection:
                while True:
                    try:
                        await connection.execute(query.with_for_update(nowait=True))
                    except DBAPIError:
                        return
                    finally:
                        await connection.rollback()
                    await asyncio.sleep(0.01)

        async def later(call) -> None:
            async with asyncio.timeout(10):
                await first_has_the_row()
            await call()

        calls = [enable, downgrade] if first == "enable" else [downgrade, enable]
        outcomes = await asyncio.gather(calls[0](), later(calls[1]), return_exceptions=True)
        assert outcomes[0] is None and isinstance(outcomes[1], ConflictError), outcomes
        assert outcomes[1].code == "PLAN_SOURCE_LIMIT_EXCEEDED"
        async with async_sessionmaker(engines[0])() as session:
            tenant = await session.get_one(Tenant, result.tenant.id)
            assert (tenant.plan_code, await count_enabled_sources(session, tenant.id)) == (
                ("pro", 3) if first == "enable" else ("starter", 2)
            )
    finally:
        for engine in engines:
            await engine.dispose()
