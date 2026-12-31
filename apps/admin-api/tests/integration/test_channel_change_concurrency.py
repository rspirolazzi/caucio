from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from admin_api.core.errors import ConflictError
from admin_api.domain.channels import Channel
from admin_api.domain.connections import ConnectionEnvironment
from admin_api.domain.tenant import Tenant, TenantChannel
from admin_api.integrations.channels.base import Credentials
from admin_api.integrations.fakes import build_fake_stack
from admin_api.services.channels import changes
from admin_api.services.channels.changes import request_add, request_removal
from admin_api.services.channels.queries import unfinished_changes
from admin_api.services.connections.connect import ConnectionData, channel_clients
from admin_api.services.connections.credentials import get_connection
from admin_api.services.licensing import operations
from admin_api.services.licensing.plan_change import change_tenant_plan
from tests.channel_fakes import FakeChannels
from tests.helpers import intake_tenant, run_attempt
from tests.platform_db import alembic, platform_url

pytestmark = pytest.mark.integration
Call = Callable[[AsyncSession], Awaitable[object]]


@pytest.fixture
async def platform(postgres_container):
    await asyncio.to_thread(alembic, postgres_container, "upgrade", "head")
    # Two engines, like two processes.
    engines = [create_async_engine(platform_url(postgres_container)) for _ in range(2)]
    yield [async_sessionmaker(engine, expire_on_commit=False) for engine in engines]
    for engine in engines:
        await engine.dispose()


async def _tenant(session: AsyncSession, stack, settings, **intake) -> Tenant:
    result = await intake_tenant(session, stack=stack, **intake)
    await run_attempt(session, attempt_id=result.attempt.id, stack=stack, settings=settings)
    return result.tenant


async def _overlap(platform, tenant_id, calls: list[Call]) -> list[object]:
    """The first one keeps the row until the second one is about to ask for it."""
    original = operations.lock_tenant
    second_arrives = asyncio.Event()

    async def first(call: Call) -> object:
        async with platform[0]() as session:
            await original(session, tenant_id)
            async with asyncio.timeout(10):
                await second_arrives.wait()
            return await call(session)

    async def second(call: Call) -> object:
        query = select(Tenant.id).where(Tenant.id == tenant_id).with_for_update(nowait=True)
        async with asyncio.timeout(10):
            while True:
                async with platform[1]() as probe:
                    try:
                        await probe.execute(query)
                    except DBAPIError:
                        break
                await asyncio.sleep(0.01)
        async with platform[1]() as session:
            second_arrives.set()
            return await call(session)

    return await asyncio.gather(first(calls[0]), second(calls[1]), return_exceptions=True)


async def _count(platform, tenant_id) -> int:
    async with platform[0]() as session:
        return await session.scalar(
            select(func.count())
            .select_from(TenantChannel)
            .where(TenantChannel.tenant_id == tenant_id)
        )


def _add(tenant_id, channel: Channel, stack) -> Call:
    return partial(request_add, tenant_id=tenant_id, channel=channel, actor="operator", stack=stack)


def _remove(tenant_id, channel: Channel) -> Call:
    return partial(request_removal, tenant_id=tenant_id, channel=channel, actor="operator")


async def test_two_channels_for_one_place(platform, fake_stack, settings) -> None:
    async with platform[0]() as session:
        tenant = await _tenant(session, fake_stack, settings, channels=["rappi"])
    first, second = await _overlap(
        platform, tenant.id,
        [_add(tenant.id, channel, fake_stack) for channel in (Channel.GLOVO, Channel.CABIFY)],
    )
    assert not isinstance(first, BaseException), first
    assert isinstance(second, ConflictError) and second.code == "PLAN_SOURCE_LIMIT_EXCEEDED"
    assert await _count(platform, tenant.id) == 2


async def test_the_same_channel_twice(platform, fake_stack, settings) -> None:
    async with platform[0]() as session:
        tenant = await _tenant(session, fake_stack, settings, channels=["rappi"])
    call = _add(tenant.id, Channel.GLOVO, fake_stack)
    first, second = await _overlap(platform, tenant.id, [call, call])
    assert first.id == second.id


async def test_two_removals_leave_one_channel(
    platform, fake_stack, settings
) -> None:
    async with platform[0]() as session:
        tenant = await _tenant(session, fake_stack, settings, channels=["rappi", "glovo"])
    first, second = await _overlap(
        platform, tenant.id,
        [_remove(tenant.id, channel) for channel in (Channel.RAPPI, Channel.GLOVO)],
    )
    assert not isinstance(first, BaseException), first
    assert isinstance(second, ConflictError) and second.code == "LAST_CHANNEL"
    assert await _count(platform, tenant.id) == 1


@pytest.mark.parametrize("order", ["add", "downgrade"])
async def test_an_add_and_a_smaller_plan(
    platform, fake_stack, settings, order
) -> None:
    async with platform[0]() as session:
        tenant = await _tenant(
            session, fake_stack, settings, plan_code="pro", channels=["rappi", "glovo"]
        )
    calls = [
        _add(tenant.id, Channel.CABIFY, fake_stack),
        partial(
            change_tenant_plan,
            tenant_id=tenant.id, plan_code="starter", actor="operator", stack=fake_stack,
        ),
    ]
    first, second = await _overlap(
        platform, tenant.id, calls if order == "add" else calls[::-1]
    )
    assert not isinstance(first, BaseException), first
    assert isinstance(second, ConflictError) and second.code == "PLAN_SOURCE_LIMIT_EXCEEDED"
    assert await _count(platform, tenant.id) == (3 if order == "add" else 2)


async def test_two_tenants_with_the_same_store_at_once(
    platform, settings, monkeypatch
) -> None:
    """Both are admitted, and the database decides."""
    FakeChannels().install(monkeypatch)
    stack = build_fake_stack()
    async with platform[0]() as session:
        first = await _tenant(session, stack, settings, name="Uno")
        second = await _tenant(session, stack, settings, name="Dos")
    write = changes.write_connection

    async def after_the_other_one(session, connection, **options):
        async with platform[1]() as other:
            await write(other, None, **options | {"tenant_id": first.id})
            await other.commit()
        stored.update(stack.state.secrets)
        return await write(session, connection, **options)

    stored: dict = {}
    monkeypatch.setattr(changes, "write_connection", after_the_other_one)
    data = ConnectionData(
        ConnectionEnvironment.SANDBOX, "AR", "store-1", None, Credentials("client", "secret")
    )
    async with (
        platform[0]() as session,
        channel_clients(settings, stack.secret_store) as clients,
    ):
        with pytest.raises(ConflictError) as error:
            await changes.request_connect(
                session, tenant_id=second.id, channel=Channel.RAPPI, data=data,
                expected_configured_at=None, actor="ana", stack=stack, clients=clients,
            )
        assert error.value.code == "CHANNEL_STORE_IN_USE"
        assert await get_connection(session, second.id, Channel.RAPPI) is None
        assert await unfinished_changes(session, second.id) == {}
    # The keys that were stored for nothing are not left.
    assert stack.state.secrets == stored
