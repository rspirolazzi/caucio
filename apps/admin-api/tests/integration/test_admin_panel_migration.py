from __future__ import annotations

import uuid

import asyncpg
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.domain.activity import ActivityOutcome, OperatorActivity
from admin_api.domain.channel_changes import (
    ChannelChange,
    ChannelChangeAction,
    ChannelChangeStatus,
)
from admin_api.domain.channels import Channel
from admin_api.domain.operators import Operator, OperatorRecoveryCode, OperatorRole
from admin_api.domain.tenant import Tenant, TenantStatus
from tests.platform_db import alembic, platform_url
from tests.tenant_db import tenant_database, tenant_statements

pytestmark = pytest.mark.integration


@pytest.fixture
async def sessions(postgres_container):
    alembic(postgres_container, "upgrade", "head")
    engine = create_async_engine(platform_url(postgres_container))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _save(sessions, *rows) -> None:
    async with sessions() as session:
        session.add_all(rows)
        await session.commit()


async def _tenant(sessions) -> uuid.UUID:
    tenant = Tenant(
        slug=f"t-{uuid.uuid4().hex[:8]}",
        name="T",
        country_code="AR",
        plan_code="starter",
        status=TenantStatus.ACTIVE,
    )
    await _save(sessions, tenant)
    return tenant.id


def _change(tenant_id: uuid.UUID, **values) -> ChannelChange:
    return ChannelChange(
        **{
            "tenant_id": tenant_id,
            "channel": Channel.RAPPI,
            "action": ChannelChangeAction.ADD,
            "requested_by": "op",
            "last_requested_by": "op",
            **values,
        }
    )


async def test_operators(sessions) -> None:
    operator = Operator(email="a@example.com", role=OperatorRole.ADMIN, password_hash="x")
    await _save(sessions, operator)
    with pytest.raises(IntegrityError):
        await _save(
            sessions, Operator(email="a@example.com", role=OperatorRole.READ, password_hash="x")
        )
    code = {"operator_id": operator.id, "code_hash": "h" * 64}
    await _save(sessions, OperatorRecoveryCode(**code))
    with pytest.raises(IntegrityError):
        await _save(sessions, OperatorRecoveryCode(**code))


async def test_one_unfinished_change_per_channel(sessions) -> None:
    first, second = await _tenant(sessions), await _tenant(sessions)
    await _save(
        sessions,
        _change(first, status=ChannelChangeStatus.SUCCEEDED),
        _change(first, status=ChannelChangeStatus.CANCELLED),
        _change(first, status=ChannelChangeStatus.INCOMPLETE),
        _change(first, channel=Channel.GLOVO),
        _change(second),
    )
    with pytest.raises(IntegrityError):
        await _save(sessions, _change(first, action=ChannelChangeAction.REMOVE))


async def test_the_activity_is_completed_once(sessions) -> None:
    tenant_id = await _tenant(sessions)
    entry = OperatorActivity(actor="op", action="createTenant", correlation_id="c")
    other = OperatorActivity(actor="op", action="suspendTenant", correlation_id="c", tenant_id=tenant_id)
    await _save(sessions, entry, other)

    async def execute(statement: str, identifier: uuid.UUID, **values) -> None:
        async with sessions() as session:
            await session.execute(text(statement), {"id": identifier, **values})
            await session.commit()

    where = "WHERE id = :id"
    for changes in (
        "actor = 'x'",
        "error_code = 'X'",  # Without the outcome.
        "outcome = 'succeeded', actor = 'x'",
        "outcome = 'succeeded', action = 'x'",
        "outcome = 'succeeded', occurred_at = now()",
        "outcome = 'succeeded', tenant_id = NULL",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            await execute(f"UPDATE operator_activity SET {changes} {where}", other.id)
    await execute(
        f"UPDATE operator_activity SET outcome = 'succeeded', tenant_id = :tenant {where}",
        entry.id,
        tenant=tenant_id,
    )
    for statement in (
        f"UPDATE operator_activity SET outcome = 'failed' {where}",
        f"DELETE FROM operator_activity {where}",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            await execute(statement, entry.id)
    async with sessions() as session:
        stored = await session.get(OperatorActivity, entry.id)
        assert (stored.outcome, stored.tenant_id) == (ActivityOutcome.SUCCEEDED, tenant_id)
        rows = await session.execute(select(OperatorActivity.id))
        assert len(rows.all()) == 2


async def test_downgrade_and_upgrade(sessions, postgres_container) -> None:
    await _save(sessions, _change(await _tenant(sessions)))
    alembic(postgres_container, "downgrade", "0006")
    async with sessions() as session:
        tables = await session.execute(
            text(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_name LIKE 'operator%' OR table_name = 'channel_changes'"
            )
        )
        assert tables.all() == []
    alembic(postgres_container, "upgrade", "head")
    await _save(sessions, OperatorActivity(action="login", correlation_id="c"))


async def test_models_match_the_migration(sessions, postgres_container) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from admin_api.db.base import Base

    engine = create_async_engine(platform_url(postgres_container))
    async with engine.connect() as connection:
        changes = await connection.run_sync(
            lambda sync: compare_metadata(
                MigrationContext.configure(sync, opts={"compare_type": True}), Base.metadata
            )
        )
    await engine.dispose()
    names = ("operator", "channel_change", "template_version")
    assert [item for item in changes if any(name in repr(item) for name in names)] == []


async def test_the_database_of_a_tenant(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, _):
        # Running it again must not lose the name that the operator wrote.
        await connection.execute("UPDATE merchant_profile SET name = 'Pizzería Sur'")
        for statement in tenant_statements(5):
            await connection.execute(statement)
        rows = await connection.fetch("SELECT name FROM merchant_profile")
        assert [row["name"] for row in rows] == ["Pizzería Sur"]
        with pytest.raises(asyncpg.UniqueViolationError):
            await connection.execute("INSERT INTO merchant_profile DEFAULT VALUES")
        with pytest.raises(asyncpg.CheckViolationError):
            await connection.execute("INSERT INTO merchant_profile (id) VALUES (false)")
        await connection.fetch("SELECT password_expires_at, revoked_at FROM panel_user")
        for statement in tenant_statements(5, "down"):
            await connection.execute(statement)
        assert await connection.fetchval("SELECT to_regclass('merchant_profile')") is None
