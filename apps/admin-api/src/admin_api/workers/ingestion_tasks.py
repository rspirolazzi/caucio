from __future__ import annotations

import asyncio
import uuid

from admin_api.core.config import get_settings
from admin_api.core.logging import configure_logging, get_logger
from admin_api.db.session import new_engine_and_sessionmaker
from admin_api.domain.tenant import Tenant
from admin_api.integrations.factory import build_integration_stack
from admin_api.services.ingestion.reconciliation import (
    reconcile_active_tenants,
    reconcile_routes,
)
from admin_api.workers.celery_app import celery_app

logger = get_logger(__name__)


async def _reconcile_all() -> list[str]:
    settings = get_settings()
    configure_logging(settings.log_level)
    stack = build_integration_stack(settings)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            return await reconcile_active_tenants(session, stack=stack, settings=settings)
    finally:
        await engine.dispose()


async def _sync_routes(tenant_id: str) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    stack = build_integration_stack(settings)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            tenant = await session.get(Tenant, uuid.UUID(tenant_id))
            if tenant is None:
                return 0
            changed = await reconcile_routes(session, tenant=tenant, stack=stack)
            await session.commit()
            return changed
    finally:
        await engine.dispose()


@celery_app.task(name="admin_api.reconcile_ingestion_tenants")
def reconcile_ingestion_task() -> list[str]:
    return asyncio.run(_reconcile_all())


@celery_app.task(
    bind=True,
    name="admin_api.sync_ingress_routes",
    max_retries=5,
    default_retry_delay=30,
)
def sync_ingress_routes_task(self, tenant_id: str) -> int:
    try:
        return asyncio.run(_sync_routes(tenant_id))
    except Exception as exc:  # noqa: BLE001
        logger.exception("ingress_route_sync_failed", tenant_id=tenant_id)
        raise self.retry(
            exc=exc, countdown=min(300, 30 * (self.request.retries + 1))
        ) from exc


def enqueue_sync_ingress_routes(tenant_id: uuid.UUID | str) -> None:
    sync_ingress_routes_task.delay(str(tenant_id))
