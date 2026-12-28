"""Acceptance of the changes: a short transaction with the row of the tenant locked."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import ConflictError, ErrorCode, NotFoundError
from admin_api.core.logging import get_logger
from admin_api.db.base import utcnow
from admin_api.domain.channel_changes import (
    ChannelChange,
    ChannelChangeAction,
    ChannelChangeStatus,
)
from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import SourceConfigStatus
from admin_api.domain.tenant import Tenant, TenantChannel, TenantStatus
from admin_api.integrations.convoy_read import count_pending
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.channels.queries import get_change, unfinished_changes
from admin_api.services.ingestion.source_config import get_source_config, get_tenant_channel
from admin_api.services.licensing.operations import ABANDONED_AFTER, ensure_no_operation
from admin_api.services.licensing.plans import ensure_room_for_source
from admin_api.services.licensing.resources import count_enabled_sources

logger = get_logger(__name__)


async def _lock_active_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    tenant = await ensure_no_operation(session, tenant_id)
    if tenant.status == TenantStatus.SUSPENDED:
        raise ConflictError(
            code=ErrorCode.TENANT_SUSPENDED,
            detail="The channels of a suspended tenant cannot change",
        )
    if tenant.status != TenantStatus.ACTIVE:
        raise ConflictError(
            code=ErrorCode.INVALID_TENANT_STATUS, detail="The tenant is not active"
        )
    return tenant


def _unfinished_error() -> ConflictError:
    return ConflictError(
        code=ErrorCode.CHANNEL_CHANGE_UNFINISHED,
        detail="Another change of this channel has not finished",
    )


async def _queue(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    channel: Channel,
    action: ChannelChangeAction,
    actor: str,
) -> ChannelChange:
    change = ChannelChange(
        tenant_id=tenant_id,
        channel=channel,
        action=action,
        status=ChannelChangeStatus.QUEUED,
        requested_by=actor,
        last_requested_by=actor,
    )
    session.add(change)
    await session.commit()
    logger.info(
        "channel_change_requested",
        change_id=str(change.id),
        tenant_id=str(tenant_id),
        channel=channel.value,
        action=action.value,
    )
    return change


async def request_add(
    session: AsyncSession, *, tenant_id: uuid.UUID, channel: Channel, actor: str, stack: Any
) -> ChannelChange:
    """The channel takes its place in the plan now, before its resources exist."""
    tenant = await _lock_active_tenant(session, tenant_id)
    current = (await unfinished_changes(session, tenant_id)).get(channel)
    if current is not None:
        if current.action == ChannelChangeAction.ADD:
            return current
        raise _unfinished_error()
    if await get_tenant_channel(session, tenant_id, channel) is not None:
        raise ConflictError(
            code=ErrorCode.CHANNEL_ALREADY_ADDED, detail="The tenant already has this channel"
        )
    enabled = await count_enabled_sources(session, tenant_id)
    await ensure_room_for_source(tenant, enabled=enabled, stack=stack)
    session.add(TenantChannel(tenant_id=tenant_id, channel=channel))
    return await _queue(
        session, tenant_id=tenant_id, channel=channel, action=ChannelChangeAction.ADD, actor=actor
    )


async def request_removal(
    session: AsyncSession, *, tenant_id: uuid.UUID, channel: Channel, actor: str
) -> ChannelChange:
    """The channel leaves the tenant now. The worker deletes its resources."""
    await _lock_active_tenant(session, tenant_id)
    current = (await unfinished_changes(session, tenant_id)).get(channel)
    if current is not None and current.action == ChannelChangeAction.REMOVE:
        return current
    if current is not None and current.status != ChannelChangeStatus.INCOMPLETE:
        raise _unfinished_error()
    tenant_channel = await get_tenant_channel(session, tenant_id, channel)
    if tenant_channel is None:
        raise NotFoundError(
            code=ErrorCode.CHANNEL_NOT_SELECTED, detail="The tenant does not have this channel"
        )
    total = await session.scalar(
        select(func.count()).select_from(TenantChannel).where(TenantChannel.tenant_id == tenant_id)
    )
    if total == 1:
        raise ConflictError(
            code=ErrorCode.LAST_CHANNEL, detail="A tenant needs at least one channel"
        )
    if current is not None:
        current.status = ChannelChangeStatus.CANCELLED
        current.finished_at = utcnow()
    config = await get_source_config(session, tenant_id, channel)
    if config is not None:
        # Any synchronization of routes withdraws it from now on, also if this change fails.
        config.status = SourceConfigStatus.DISABLED
    await session.delete(tenant_channel)
    # The cancelled change has to leave the unique index before the new one enters.
    await session.flush()
    return await _queue(
        session,
        tenant_id=tenant_id,
        channel=channel,
        action=ChannelChangeAction.REMOVE,
        actor=actor,
    )


async def retry_change(
    session: AsyncSession, *, tenant_id: uuid.UUID, change_id: uuid.UUID, actor: str
) -> ChannelChange:
    await get_change(session, tenant_id=tenant_id, change_id=change_id)
    await _lock_active_tenant(session, tenant_id)
    # Of two simultaneous retries, the second one waited and finds it queued.
    change = await get_change(session, tenant_id=tenant_id, change_id=change_id)
    if change.status != ChannelChangeStatus.INCOMPLETE:
        raise ConflictError(
            code=ErrorCode.CHANNEL_CHANGE_NOT_RETRYABLE,
            detail="Only an incomplete change can be retried",
        )
    change.status = ChannelChangeStatus.QUEUED
    change.last_requested_by = actor
    await session.commit()
    return change


async def pending_deliveries(
    session: AsyncSession, *, tenant_id: uuid.UUID, channel: Channel, stack: Any
) -> int | None:
    """What would be lost by removing the channel. None if Convoy cannot tell."""
    if await get_tenant_channel(session, tenant_id, channel) is None:
        raise NotFoundError(
            code=ErrorCode.CHANNEL_NOT_SELECTED, detail="The tenant does not have this channel"
        )
    config = await get_source_config(session, tenant_id, channel)
    if config is None:
        return 0
    try:
        return await count_pending(
            stack.convoy, project_id=config.convoy_project_id, endpoint_id=config.endpoint_id
        )
    except IntegrationError as exc:
        logger.warning(
            "pending_deliveries_not_read",
            tenant_id=str(tenant_id),
            channel=channel.value,
            error_code=exc.code,
        )
        return None


async def resend_abandoned_changes(
    session: AsyncSession, *, enqueue: Callable[[uuid.UUID], None]
) -> list[uuid.UUID]:
    """As with the license operations: a second message for the same change does no harm."""
    now = utcnow()
    result = await session.scalars(
        select(ChannelChange)
        .where(
            ChannelChange.status.in_([ChannelChangeStatus.QUEUED, ChannelChangeStatus.RUNNING]),
            ChannelChange.updated_at < now - ABANDONED_AFTER,
        )
        .with_for_update(skip_locked=True)
    )
    resent = []
    for change in result:
        enqueue(change.id)
        change.updated_at = now  # Gives the new message the same time to arrive.
        resent.append(change.id)
    # Only now: if the queue is down, the next run finds them again.
    await session.commit()
    return resent
