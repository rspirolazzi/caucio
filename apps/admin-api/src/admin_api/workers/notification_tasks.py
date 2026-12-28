from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import Any

from admin_api.core.config import get_settings
from admin_api.core.logging import configure_logging
from admin_api.db.session import new_engine_and_sessionmaker
from admin_api.integrations.factory import build_integration_stack
from admin_api.services.notifications.enablement import enable_notifications
from admin_api.services.notifications.ingestion_failures import report_ingestion_failures
from admin_api.workers.celery_app import celery_app


async def _enable_notifications() -> dict[str, Any]:
    settings = get_settings()
    configure_logging(settings.log_level)
    stack = build_integration_stack(settings)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            return asdict(await enable_notifications(session, stack=stack, settings=settings))
    finally:
        await engine.dispose()


@celery_app.task(name="admin_api.enable_notifications")
def enable_notifications_task() -> dict[str, Any]:
    """Not scheduled: an operator runs it once, because it restarts tenant containers."""
    return asyncio.run(_enable_notifications())


async def _report_ingestion_failures() -> dict[str, int]:
    settings = get_settings()
    configure_logging(settings.log_level)
    stack = build_integration_stack(settings)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            return await report_ingestion_failures(session, stack=stack)
    finally:
        await engine.dispose()


@celery_app.task(name="admin_api.report_ingestion_failures")
def report_ingestion_failures_task() -> dict[str, int]:
    return asyncio.run(_report_ingestion_failures())
