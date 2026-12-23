from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

from sqlalchemy import select

from admin_api.core.config import get_settings
from admin_api.core.logging import configure_logging, get_logger
from admin_api.db.base import utcnow
from admin_api.db.session import new_engine_and_sessionmaker
from admin_api.domain.provisioning import AttemptStatus, ProvisioningAttempt
from admin_api.integrations.factory import build_integration_stack
from admin_api.services.provisioning.orchestrator import (
    ProvisioningFailed,
    run_provisioning_attempt,
)
from admin_api.services.provisioning.rollback import cleanup_attempt
from admin_api.workers.celery_app import celery_app

logger = get_logger(__name__)


def enqueue_provisioning_task(attempt_id: uuid.UUID | str) -> None:
    provision_tenant_task.delay(str(attempt_id))


def enqueue_cleanup_task(attempt_id: uuid.UUID | str) -> None:
    cleanup_tenant_task.delay(str(attempt_id))


async def _provision(attempt_id: str) -> bool:
    settings = get_settings()
    configure_logging(settings.log_level)
    stack = build_integration_stack(settings)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    failed = False
    try:
        async with sessionmaker() as session:
            try:
                await run_provisioning_attempt(
                    session,
                    attempt_id=uuid.UUID(attempt_id),
                    stack=stack,
                    settings=settings,
                )
            except ProvisioningFailed:
                failed = True
    finally:
        await engine.dispose()
    return failed


async def _cleanup(attempt_id: str) -> bool:
    settings = get_settings()
    configure_logging(settings.log_level)
    stack = build_integration_stack(settings)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            return await cleanup_attempt(
                session, attempt_id=uuid.UUID(attempt_id), stack=stack
            )
    finally:
        await engine.dispose()


async def _recover_stale_attempts() -> list[str]:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    recovered: list[str] = []
    cutoff = utcnow() - timedelta(seconds=settings.provisioning_recovery_stale_seconds)
    try:
        async with sessionmaker() as session:
            result = await session.execute(
                select(ProvisioningAttempt).where(
                    ProvisioningAttempt.status == AttemptStatus.RUNNING,
                    ProvisioningAttempt.updated_at < cutoff,
                )
            )
            for attempt in result.scalars().all():
                attempt.status = AttemptStatus.QUEUED
                attempt.current_step = None
                recovered.append(str(attempt.id))
            await session.commit()
    finally:
        await engine.dispose()
    return recovered


@celery_app.task(bind=True, name="admin_api.provision_tenant", max_retries=3)
def provision_tenant_task(self, attempt_id: str) -> None:
    try:
        failed = asyncio.run(_provision(attempt_id))
    except Exception as exc:  # noqa: BLE001
        logger.exception("provisioning_task_error", provisioning_id=attempt_id)
        raise self.retry(exc=exc, countdown=min(60, 10 * (self.request.retries + 1))) from exc
    if failed:
        enqueue_cleanup_task(attempt_id)


@celery_app.task(bind=True, name="admin_api.cleanup_tenant", max_retries=3)
def cleanup_tenant_task(self, attempt_id: str) -> None:
    try:
        asyncio.run(_cleanup(attempt_id))
    except Exception as exc:  # noqa: BLE001
        logger.exception("cleanup_task_error", provisioning_id=attempt_id)
        raise self.retry(exc=exc, countdown=min(60, 10 * (self.request.retries + 1))) from exc


@celery_app.task(name="admin_api.recover_stale_attempts")
def recover_stale_attempts() -> list[str]:
    recovered = asyncio.run(_recover_stale_attempts())
    for attempt_id in recovered:
        try:
            enqueue_provisioning_task(attempt_id)
        except Exception:  # noqa: BLE001
            logger.exception("recover_attempt_enqueue_failed", provisioning_id=attempt_id)
    return recovered
