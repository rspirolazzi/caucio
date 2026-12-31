from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.domain.channel_changes import ChannelChange, ChannelChangeAction
from admin_api.domain.channels import Channel
from admin_api.domain.connections import (
    ChannelConnection,
    ConnectionEnvironment,
    ConnectionStatus,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from tests.platform_db import alembic, platform_url

pytestmark = pytest.mark.integration

MOMENT = "timestamp with time zone"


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


def _connection(tenant_id: uuid.UUID, channel: Channel = Channel.RAPPI, **values):
    return ChannelConnection(
        **{
            "tenant_id": tenant_id,
            "channel": channel,
            "environment": ConnectionEnvironment.SANDBOX,
            "country": "AR",
            "store_id": "900",
            "chain_id": "chain" if channel == Channel.PEDIDOSYA else None,
            "credentials_ref": "local:x",
            **values,
        }
    )


async def test_columns(sessions) -> None:
    async with sessions() as session:
        rows = await session.execute(
            text(
                "SELECT column_name, data_type, character_maximum_length, is_nullable"
                " FROM information_schema.columns WHERE table_name = 'channel_connections'"
            )
        )
        varchar = "character varying"
        assert {row[0]: tuple(row[1:]) for row in rows} == {
            "id": ("uuid", None, "NO"),
            "tenant_id": ("uuid", None, "NO"),
            "channel": (varchar, 32, "NO"),
            "environment": (varchar, 16, "NO"),
            "country": ("character", 2, "NO"),
            "store_id": (varchar, 64, "NO"),
            "chain_id": (varchar, 64, "YES"),
            "credentials_ref": (varchar, 255, "NO"),
            "webhook_secrets_ref": (varchar, 255, "YES"),
            "status": (varchar, 24, "NO"),
            "checked_at": (MOMENT, None, "YES"),
            "error_code": (varchar, 64, "YES"),
            "reconciled_until": (MOMENT, None, "YES"),
            "configured_at": (MOMENT, None, "NO"),
            "created_at": (MOMENT, None, "NO"),
            "updated_at": (MOMENT, None, "NO"),
        }


async def test_one_connection_per_channel_and_one_tenant_per_store(sessions) -> None:
    first, second = await _tenant(sessions), await _tenant(sessions)
    connection = _connection(first)
    await _save(sessions, connection, _connection(first, Channel.PEDIDOSYA))
    assert connection.status == ConnectionStatus.CONNECTING
    with pytest.raises(IntegrityError, match="uq_channel_connections_tenant_channel"):
        await _save(sessions, _connection(first, store_id="901"))
    with pytest.raises(IntegrityError, match="uq_channel_connections_store"):
        await _save(sessions, _connection(second))
    # The number of a store in the test environment says nothing of production.
    await _save(sessions, _connection(second, environment=ConnectionEnvironment.PRODUCTION))


@pytest.mark.parametrize(
    ("channel", "chain_id", "constraint"),
    [
        (Channel.PEDIDOSYA, None, "chain"),
        (Channel.RAPPI, "chain", "chain"),
        (Channel.GLOVO, None, "channel"),
    ],
)
async def test_what_each_channel_needs(sessions, channel, chain_id, constraint) -> None:
    connection = _connection(await _tenant(sessions), channel, chain_id=chain_id)
    with pytest.raises(IntegrityError, match=f"ck_channel_connections_{constraint}"):
        await _save(sessions, connection)


async def test_downgrade_and_upgrade(sessions, postgres_container) -> None:
    tenant_id = await _tenant(sessions)

    def change(action: ChannelChangeAction) -> ChannelChange:
        return ChannelChange(
            tenant_id=tenant_id,
            channel=Channel.RAPPI if action == ChannelChangeAction.CONNECT else Channel.GLOVO,
            action=action,
            requested_by="op",
            last_requested_by="op",
        )

    await _save(
        sessions,
        _connection(tenant_id),
        change(ChannelChangeAction.CONNECT),
        change(ChannelChangeAction.ADD),
    )
    alembic(postgres_container, "downgrade", "0007")
    async with sessions() as session:
        actions = await session.execute(text("SELECT action FROM channel_changes"))
        assert actions.scalars().all() == ["add"]
        table = await session.scalar(text("SELECT to_regclass('channel_connections')"))
        assert table is None
    with pytest.raises(IntegrityError, match="channel_change_action"):
        await _save(sessions, change(ChannelChangeAction.CONNECT))
    alembic(postgres_container, "upgrade", "head")
    await _save(
        sessions,
        _connection(tenant_id),
        change(ChannelChangeAction.CONNECT),
    )


async def test_the_model_matches_the_migration(sessions, postgres_container) -> None:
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
    assert [item for item in changes if "channel_connection" in repr(item)] == []
