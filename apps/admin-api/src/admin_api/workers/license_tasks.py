from __future__ import annotations

import asyncio
import uuid

from admin_api.core.config import get_settings
from admin_api.core.logging import configure_logging, get_logger
from admin_api.db.session import new_engine_and_sessionmaker
from admin_api.integrations.factory import build_integration_stack
from admin_api.services.licensing.operations import resend_abandoned_operations
from admin_api.services.licensing.runner import run_operation
from admin_api.workers.celery_app import celery_app

logger = get_logger(__name__)


async def _run(operation_id: str) -> str | None:
    settings = get_settings()
    configure_logging(settings.log_level)
    stack = build_integration_stack(settings)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            status = await run_operation(
                session, engine=engine, operation_id=uuid.UUID(operation_id), stack=stack
            )
            return status.value if status else None
    finally:
        await engine.dispose()


@celery_app.task(bind=True, name="admin_api.run_license_operation", max_retries=3)
def run_license_operation_task(self, operation_id: str) -> str | None:
    """A failed step is not an error of the task: it leaves the operation incomplete."""
    try:
        return asyncio.run(_run(operation_id))
    except Exception as exc:  # noqa: BLE001
        logger.exception("license_operation_task_error", operation_id=operation_id)
        raise self.retry(exc=exc, countdown=min(60, 10 * (self.request.retries + 1))) from exc


def enqueue_license_operation(operation_id: uuid.UUID | str) -> None:
    run_license_operation_task.delay(str(operation_id))


async def _recover() -> list[str]:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            resent = await resend_abandoned_operations(session, enqueue=enqueue_license_operation)
    finally:
        await engine.dispose()
    if resent:
        logger.warning("license_operations_resent", operation_ids=[str(item) for item in resent])
    return [str(item) for item in resent]


@celery_app.task(name="admin_api.recover_license_operations")
def recover_license_operations_task() -> list[str]:
    return asyncio.run(_recover())
