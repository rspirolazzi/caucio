"""Two administrators that remove each other at the same time, against PostgreSQL."""

from __future__ import annotations

import asyncio
from functools import partial

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.core.errors import ConflictError
from admin_api.domain.operators import Operator, OperatorRole, OperatorStatus
from admin_api.services.operators import accounts
from tests.platform_db import alembic, platform_url

pytestmark = pytest.mark.integration

SEEN = {"expected_role": OperatorRole.ADMIN, "expected_status": OperatorStatus.ACTIVE}
DISABLE = partial(
    accounts.update_operator, role=OperatorRole.ADMIN, status=OperatorStatus.DISABLED, **SEEN
)
DEMOTE = partial(
    accounts.update_operator, role=OperatorRole.READ, status=OperatorStatus.ACTIVE, **SEEN
)


@pytest.fixture
async def sessions(postgres_container):
    await asyncio.to_thread(alembic, postgres_container, "upgrade", "head")
    engine = create_async_engine(platform_url(postgres_container))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _create(sessions, *emails: str) -> list[Operator]:
    async with sessions() as session:
        operators = [
            Operator(email=email, role=OperatorRole.ADMIN, password_hash="unused")
            for email in emails
        ]
        session.add_all(operators)
        await session.commit()
    return operators


async def _at_once(sessions, *calls) -> list[object]:
    """Both wait for the same rows, so they surely compete."""

    async def run(call) -> object:
        async with sessions() as session:
            result = await call(session)
            await session.commit()
            return result

    async with sessions() as blocker, sessions() as observer:
        await blocker.execute(select(Operator).with_for_update())
        running = [asyncio.create_task(run(call)) for call in calls]
        waiting = 0
        for _ in range(100):
            waiting = await observer.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            )
            await observer.rollback()
            if waiting == len(calls):
                break
            await asyncio.sleep(0.05)
        assert waiting == len(calls), "They did not compete"
        await blocker.rollback()
    return await asyncio.gather(*running, return_exceptions=True)


@pytest.mark.parametrize("first", [DISABLE, DEMOTE])
@pytest.mark.parametrize("second", [DISABLE, DEMOTE])
async def test_one_administrator_stays(sessions, first, second) -> None:
    ana, bea = await _create(sessions, "ana@example.com", "bea@example.com")
    results = await _at_once(
        sessions,
        lambda session: first(session, bea.id),
        lambda session: second(session, ana.id),
    )
    [rejected] = [result for result in results if isinstance(result, BaseException)]
    assert isinstance(rejected, ConflictError) and rejected.code == "LAST_ADMIN"
    async with sessions() as session:
        active = await session.scalar(
            select(func.count())
            .select_from(Operator)
            .where(Operator.role == OperatorRole.ADMIN, Operator.status == OperatorStatus.ACTIVE)
        )
    assert active == 1


async def test_the_same_change_twice(sessions) -> None:
    _, bea = await _create(sessions, "ana@example.com", "bea@example.com")
    results = await _at_once(sessions, *[lambda session: DISABLE(session, bea.id)] * 2)
    [rejected] = [result for result in results if isinstance(result, BaseException)]
    assert isinstance(rejected, ConflictError) and rejected.code == "STALE_DATA"


async def test_the_same_operator_twice(sessions) -> None:
    async def create(session) -> object:
        return await accounts.create_operator(session, "ana@example.com", OperatorRole.READ)

    async def run() -> object:
        async with sessions() as session:
            created = await create(session)
            # The other one waits for this row.
            await asyncio.sleep(0.5)
            await session.commit()
            return created

    results = await asyncio.gather(run(), run(), return_exceptions=True)
    [rejected] = [result for result in results if isinstance(result, BaseException)]
    assert isinstance(rejected, ConflictError) and rejected.code == "OPERATOR_ALREADY_EXISTS"
