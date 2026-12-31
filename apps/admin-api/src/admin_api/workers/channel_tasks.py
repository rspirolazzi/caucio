from __future__ import annotations

import asyncio
import uuid
from typing import Any

from admin_api.core.config import get_settings
from admin_api.core.logging import configure_logging, get_logger
from admin_api.db.session import new_engine_and_sessionmaker
from admin_api.domain.channels import Channel
from admin_api.integrations.channels.base import TokenCache
from admin_api.integrations.channels.limits import ChannelLimits
from admin_api.integrations.factory import build_integration_stack
from admin_api.services.channels.changes import resend_abandoned_changes
from admin_api.services.channels.runner import run_change
from admin_api.services.connections.credentials import ChannelClients
from admin_api.services.connections.reconciliation import only_one, reconcile_channel
from admin_api.workers.celery_app import celery_app

logger = get_logger(__name__)
# Between runs: the channels also limit how many tokens they give.
_tokens = TokenCache()


async def _run(change_id: str) -> str | None:
    settings = get_settings()
    configure_logging(settings.log_level)
    stack = build_integration_stack(settings)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            status = await run_change(
                session,
                engine=engine,
                change_id=uuid.UUID(change_id),
                stack=stack,
                settings=settings,
            )
            return status.value if status else None
    finally:
        await engine.dispose()


@celery_app.task(bind=True, name="admin_api.run_channel_change", max_retries=3)
def run_channel_change_task(self, change_id: str) -> str | None:
    """A failed step is not an error of the task: it leaves the change incomplete."""
    try:
        return asyncio.run(_run(change_id))
    except Exception as exc:  # noqa: BLE001
        logger.exception("channel_change_task_error", change_id=change_id)
        raise self.retry(exc=exc, countdown=min(60, 10 * (self.request.retries + 1))) from exc


def enqueue_channel_change(change_id: uuid.UUID | str) -> None:
    run_channel_change_task.delay(str(change_id))


async def _recover() -> list[str]:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            resent = await resend_abandoned_changes(session, enqueue=enqueue_channel_change)
    finally:
        await engine.dispose()
    if resent:
        logger.warning("channel_changes_resent", change_ids=[str(item) for item in resent])
    return [str(item) for item in resent]


@celery_app.task(name="admin_api.recover_channel_changes")
def recover_channel_changes_task() -> list[str]:
    return asyncio.run(_recover())


async def _reconcile(channel: Channel) -> dict[str, int]:
    settings = get_settings()
    configure_logging(settings.log_level)
    stack: Any = build_integration_stack(settings)
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    limits = ChannelLimits.from_url(settings.redis_url)
    try:
        async with only_one(engine, channel) as free:
            if not free:
                return {}
            clients = ChannelClients(
                settings=settings,
                secret_store=stack.secret_store,
                limits=limits,
                medusa=stack.medusa,
                tokens=_tokens,
            )
            return await reconcile_channel(
                sessionmaker,
                channel,
                stack=stack,
                settings=settings,
                clients=clients,
                limits=limits,
            )
    finally:
        await limits.close()
        await engine.dispose()


@celery_app.task(name="admin_api.reconcile_channel_orders")
def reconcile_channel_orders_task(channel: str) -> dict[str, int]:
    return asyncio.run(_reconcile(Channel(channel)))
