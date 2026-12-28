from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.core.errors import ConflictError
from admin_api.core.metrics import REGISTRY
from admin_api.db.base import utcnow
from admin_api.domain.licensing import (
    LicenseAuditLog,
    LicenseOperation,
    LicenseOperationStatus,
    LicenseStep,
    LicenseStepStatus,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.services.licensing.operations import (
    request_reactivation,
    request_suspension,
    resend_abandoned_operations,
    retry_operation,
)
from admin_api.services.licensing.queries import load_license_audit
from admin_api.workers.celery_app import celery_app
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant, run_attempt
from tests.helpers import run_license_operation as run
from tests.integration.test_tenant_reactivation import STEPS as REACTIVATION
from tests.integration.test_tenant_reactivation import accept_reactivation, suspend
from tests.integration.test_tenant_suspension import CHANNELS, accept, cuts, read
from tests.integration.test_tenant_suspension import STEPS as SUSPENSION
from tests.platform_db import alembic, platform_url

pytestmark = pytest.mark.integration
INCOMPLETE, SUCCEEDED = LicenseOperationStatus.INCOMPLETE, LicenseOperationStatus.SUCCEEDED


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings):
    return await active_tenant(db_session, client, fake_stack, settings, channels=CHANNELS)


async def retry(client, tenant, operation_id) -> None:
    response = await client.post(
        f"/admin/tenants/{tenant.id}/license-operations/{operation_id}/retry",
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 202, response.text


# --- Retry


@pytest.mark.parametrize("failed", SUSPENSION)
async def test_a_suspension_only_repeats_what_failed(
    client, tenant, db_session, engine, fake_stack, failed
) -> None:
    operation_id = await accept(client, tenant)
    fake_stack.state.failures.add(SUSPENSION[failed])
    assert await run(engine, operation_id, fake_stack) == INCOMPLETE
    # It may fail again.
    await retry(client, tenant, operation_id)
    assert await run(engine, operation_id, fake_stack) == INCOMPLETE
    fake_stack.state.failures.clear()
    await retry(client, tenant, operation_id)
    assert await run(engine, operation_id, fake_stack) == SUCCEEDED

    steps = await read(client, tenant, operation_id)
    assert {key: step["attempts"] for key, step in steps.items()} == {
        key: 3 if key == failed else 1 for key in SUSPENSION
    }
    assert {step["error_code"] for step in steps.values()} == {None}
    assert all(cuts(fake_stack.state, tenant.slug).values())
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.SUSPENDED


@pytest.mark.parametrize("failed", REACTIVATION)
async def test_a_reactivation_continues_where_it_stopped(
    client, tenant, db_session, engine, fake_stack, failed
) -> None:
    await suspend(client, tenant, engine, fake_stack)
    operation_id = await accept_reactivation(client, tenant)
    fake_stack.state.failures.add(REACTIVATION[failed])
    assert await run(engine, operation_id, fake_stack) == INCOMPLETE
    fake_stack.state.failures.clear()
    await retry(client, tenant, operation_id)
    assert await run(engine, operation_id, fake_stack) == SUCCEEDED

    steps = await read(client, tenant, operation_id)
    assert {key: step["attempts"] for key, step in steps.items()} == {
        key: 2 if key == failed else 1 for key in REACTIVATION
    }
    assert not any(cuts(fake_stack.state, tenant.slug).values())
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.ACTIVE


async def test_the_health_is_checked_again_after_a_crash(
    client, tenant, db_session, engine, fake_stack
) -> None:
    await suspend(client, tenant, engine, fake_stack)
    operation_id = await accept_reactivation(client, tenant)
    # The worker died after its last step and before finishing the operation.
    operation = await db_session.get(LicenseOperation, uuid.UUID(operation_id))
    for step in operation.steps:
        step.status = LicenseStepStatus.SUCCEEDED
    operation.status = LicenseOperationStatus.RUNNING
    await db_session.commit()
    fake_stack.state.failures.add("health_check")
    assert await run(engine, operation_id, fake_stack) == INCOMPLETE
    step = (await read(client, tenant, operation_id))[LicenseStep.HEALTH_CHECK.value]
    assert (step["status"], step["attempts"]) == ("failed", 1)


async def test_each_run_is_measured_without_naming_the_tenant(
    client, tenant, engine, fake_stack
) -> None:
    def count(outcome: str) -> float:
        labels = {"action": "suspend", "outcome": outcome}
        name = "admin_api_license_operation_duration_seconds_count"
        return REGISTRY.get_sample_value(name, labels) or 0

    before = count("incomplete"), count("succeeded")
    operation_id = await accept(client, tenant)
    fake_stack.state.failures.add("medusa_access")
    await run(engine, operation_id, fake_stack)
    fake_stack.state.failures.clear()
    await retry(client, tenant, operation_id)
    await run(engine, operation_id, fake_stack)
    await run(engine, operation_id, fake_stack)  # Already finished: nothing to measure.
    assert (count("incomplete"), count("succeeded")) == (before[0] + 1, before[1] + 1)


# --- Abandoned operations


@pytest.mark.parametrize(
    ("status", "age", "resent"),
    [
        ("queued", 3, True), ("running", 3, True), ("queued", 1, False), ("running", 1, False),
        ("incomplete", 60, False), ("succeeded", 60, False),
    ],
)
async def test_only_the_abandoned_ones_are_sent_again(
    client, tenant, db_session, status, age, resent
) -> None:
    operation_id = uuid.UUID(await accept(client, tenant))
    operation = await db_session.get(LicenseOperation, operation_id)
    operation.status = LicenseOperationStatus(status)
    operation.updated_at = utcnow() - timedelta(minutes=age)
    await db_session.commit()

    def down(_operation_id) -> None:
        raise ConnectionError

    if resent:
        with pytest.raises(ConnectionError):
            await resend_abandoned_operations(db_session, enqueue=down)
        await db_session.rollback()
    sent: list[uuid.UUID] = []
    expected = [operation_id] if resent else []
    assert await resend_abandoned_operations(db_session, enqueue=sent.append) == expected
    # The next run gives time to the message that was just sent.
    assert await resend_abandoned_operations(db_session, enqueue=sent.append) == []
    assert sent == expected
    await db_session.refresh(operation)
    assert operation.status.value == status


def test_the_recovery_is_scheduled_in_the_queue_of_the_licenses() -> None:
    entry = celery_app.conf.beat_schedule["recover-license-operations"]
    assert entry["task"] in celery_app.tasks
    assert celery_app.conf.task_routes[entry["task"]] == {"queue": "licensing"}
    assert entry["options"]["expires"] < entry["schedule"]


# --- Several processes, with PostgreSQL


@pytest.fixture
async def processes(postgres_container, fake_stack, settings):
    """A tenant and two engines, like two processes."""
    await asyncio.to_thread(alembic, postgres_container, "upgrade", "head")
    engines = [create_async_engine(platform_url(postgres_container)) for _ in range(2)]
    async with async_sessionmaker(engines[0], expire_on_commit=False)() as session:
        result = await intake_tenant(session, stack=fake_stack, channels=CHANNELS)
        await run_attempt(
            session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
        )
    yield engines, result.tenant.id
    for engine in engines:
        await engine.dispose()


async def in_each(engines, *calls):
    async def one(engine, call):
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            return await call(session)

    return await asyncio.gather(
        *(one(engine, call) for engine, call in zip(engines, calls, strict=True)),
        return_exceptions=True,
    )


async def test_a_second_message_does_not_run_it_twice(processes, fake_stack) -> None:
    engines, tenant_id = processes
    async with async_sessionmaker(engines[0], expire_on_commit=False)() as session:
        operation = await request_suspension(
            session, tenant_id=tenant_id, reason="Impago", actor="operator"
        )
    fake_stack.state.latency_seconds = 0.1
    # A slow worker still has it when the recovery sends it again.
    results = await asyncio.gather(*(run(engine, operation.id, fake_stack) for engine in engines))
    assert results == [SUCCEEDED, SUCCEEDED]
    async with async_sessionmaker(engines[0])() as session:
        saved = await session.get_one(LicenseOperation, operation.id)
        assert {step.attempts for step in saved.steps} == {1}
        outcomes = await session.scalars(
            select(LicenseAuditLog.outcome).where(LicenseAuditLog.operation_id == operation.id)
        )
        assert sorted(item.value for item in outcomes) == ["requested", "succeeded"]


async def test_simultaneous_retries(processes, fake_stack) -> None:
    engines, tenant_id = processes
    async with async_sessionmaker(engines[0], expire_on_commit=False)() as session:
        operation = await request_suspension(
            session, tenant_id=tenant_id, reason="Impago", actor="operator"
        )
    fake_stack.state.failures.add("n8n_deactivate")
    assert await run(engines[0], operation.id, fake_stack) == INCOMPLETE

    async def call(session):
        return await retry_operation(
            session, tenant_id=tenant_id, operation_id=operation.id, actor="operator"
        )

    results = await in_each(engines, call, call)
    [error] = [item for item in results if isinstance(item, BaseException)]
    assert isinstance(error, ConflictError) and error.code == "LICENSE_OPERATION_IN_PROGRESS"

    # The history, one entry per page.
    outcomes, cursor = [], None
    async with async_sessionmaker(engines[0])() as session:
        for _ in range(5):
            page = await load_license_audit(session, tenant_id=tenant_id, cursor=cursor, limit=1)
            outcomes += [item.outcome.value for item in page.items]
            assert all(item.occurred_at.tzinfo for item in page.items)
            cursor = uuid.UUID(page.next_cursor) if page.next_cursor else None
    assert cursor is None
    assert outcomes == ["rejected", "requested", "incomplete", "requested", "succeeded"]


@pytest.mark.parametrize("start", ["active", "suspended"])
async def test_suspend_and_reactivate_at_the_same_time(processes, fake_stack, start) -> None:
    engines, tenant_id = processes
    async with async_sessionmaker(engines[0]).begin() as session:
        (await session.get_one(Tenant, tenant_id)).status = TenantStatus(start)

    async def suspension(session):
        return await request_suspension(
            session, tenant_id=tenant_id, reason="Impago", actor="first"
        )

    async def reactivation(session):
        return await request_reactivation(
            session, tenant_id=tenant_id, reason=None, actor="second", stack=fake_stack
        )

    results = await in_each(engines, suspension, reactivation)
    accepted, other = results if start == "active" else reversed(results)
    assert isinstance(accepted, LicenseOperation), results
    # The other one came first and had nothing to do, or came second and has to wait.
    assert other is None or (
        isinstance(other, ConflictError) and other.code == "LICENSE_OPERATION_IN_PROGRESS"
    )
    async with async_sessionmaker(engines[0])() as session:
        assert len(list(await session.scalars(select(LicenseOperation)))) == 1
