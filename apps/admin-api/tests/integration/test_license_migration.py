from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.domain.licensing import (
    LicenseAction,
    LicenseAuditAction,
    LicenseAuditLog,
    LicenseAuditOutcome,
    LicenseOperation,
    LicenseOperationStatus,
    LicenseOperationStep,
    LicenseStep,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.services.licensing.audit import record_audit
from tests.platform_db import alembic, platform_url

pytestmark = pytest.mark.integration


@pytest.fixture
async def sessions(postgres_container):
    alembic(postgres_container, "upgrade", "head")
    engine = create_async_engine(platform_url(postgres_container))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _tenant(sessions, status: TenantStatus = TenantStatus.ACTIVE) -> uuid.UUID:
    async with sessions() as session:
        tenant = Tenant(
            slug=f"t-{uuid.uuid4().hex[:8]}",
            name="T",
            country_code="AR",
            plan_code="starter",
            status=status,
        )
        session.add(tenant)
        await session.commit()
        return tenant.id


def _operation(tenant_id: uuid.UUID, **changes) -> LicenseOperation:
    values = {
        "tenant_id": tenant_id,
        "action": LicenseAction.SUSPEND,
        "reason": "No payment",
        "requested_by": "op",
        "last_requested_by": "op",
    }
    return LicenseOperation(**{**values, **changes})


async def _save(sessions, *rows) -> None:
    async with sessions() as session:
        session.add_all(rows)
        await session.commit()


async def test_new_states_and_limit(sessions) -> None:
    for status in TenantStatus:
        await _tenant(sessions, status)
    tenant_id = await _tenant(sessions)
    async with sessions() as session:
        for statement in ("status = 'other'", "max_sources = -1"):
            with pytest.raises(IntegrityError):
                await session.execute(
                    text(f"UPDATE tenants SET {statement} WHERE id = :id"), {"id": tenant_id}
                )
            await session.rollback()


async def test_one_unfinished_operation_per_tenant(sessions) -> None:
    first, second = await _tenant(sessions), await _tenant(sessions)
    done = _operation(first, status=LicenseOperationStatus.SUCCEEDED)
    pending = _operation(first, status=LicenseOperationStatus.INCOMPLETE)
    await _save(sessions, done, pending, _operation(second))
    with pytest.raises(IntegrityError):
        await _save(sessions, _operation(first, action=LicenseAction.REACTIVATE, reason=None))


async def test_a_suspension_needs_a_reason_and_steps_are_unique(sessions) -> None:
    tenant_id = await _tenant(sessions)
    with pytest.raises(IntegrityError):
        await _save(sessions, _operation(tenant_id, reason=None))
    step = {"step_key": LicenseStep.KEYGATE_LICENSE, "step_order": 1}
    operation = _operation(tenant_id, steps=[LicenseOperationStep(**step)])
    await _save(sessions, operation)
    with pytest.raises(IntegrityError):
        await _save(sessions, LicenseOperationStep(operation_id=operation.id, **step))


async def test_the_audit_log_only_grows(sessions) -> None:
    tenant_id = await _tenant(sessions)
    async with sessions() as session:
        record_audit(
            session,
            tenant_id=tenant_id,
            action=LicenseAuditAction.CHANGE_PLAN,
            outcome=LicenseAuditOutcome.REJECTED,
            actor="op",
            from_plan="pro",
            to_plan="starter",
            excess_sources=1,
        )
        await session.commit()
        for statement in (
            "UPDATE license_audit_log SET actor = 'x'",
            "DELETE FROM license_audit_log",
        ):
            with pytest.raises(DBAPIError, match="append-only"):
                await session.execute(text(statement))
            await session.rollback()
        # The history also protects its tenant.
        with pytest.raises(IntegrityError):
            await session.execute(text("DELETE FROM tenants"))
        await session.rollback()
        [entry] = (await session.execute(select(LicenseAuditLog))).scalars()
        assert entry.actor == "op"
        assert entry.details == {"from_plan": "pro", "to_plan": "starter", "excess_sources": 1}


async def test_downgrade_and_upgrade(sessions, postgres_container) -> None:
    operating = await _tenant(sessions, TenantStatus.REACTIVATING)
    active = await _tenant(sessions)
    await _save(sessions, _operation(active))
    alembic(postgres_container, "downgrade", "0005")
    async with sessions() as session:
        rows = await session.execute(text("SELECT id, status FROM tenants"))
        assert dict(tuple(row) for row in rows) == {operating: "suspended", active: "active"}
        names = await session.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'license%'")
        )
        assert names.all() == []
    alembic(postgres_container, "upgrade", "head")
    await _tenant(sessions, TenantStatus.SUSPENDING)


async def test_models_match_the_migration(sessions, postgres_container) -> None:
    """SQLite tests create the tables from the models, so both have to agree."""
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
    assert [item for item in changes if "license" in repr(item) or "max_sources" in repr(item)] == []
