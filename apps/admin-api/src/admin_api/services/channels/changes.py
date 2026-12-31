"""Acceptance of the changes: a short transaction with the row of the tenant locked."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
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
from admin_api.domain.connections import ChannelConnection
from admin_api.domain.ingestion import SourceConfigStatus
from admin_api.domain.tenant import Tenant, TenantChannel
from admin_api.integrations.channels.base import ChannelError
from admin_api.integrations.convoy_read import count_pending
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.channels.queries import get_change, unfinished_changes
from admin_api.services.connections.connect import (
    ConnectionData,
    check_data,
    delete_secrets,
    write_connection,
)
from admin_api.services.connections.credentials import ChannelClients, get_connection
from admin_api.services.ingestion.order_states import medusa_context
from admin_api.services.ingestion.source_config import (
    ensure_can_enable,
    get_source_config,
    get_tenant_channel,
    instant,
)
from admin_api.services.licensing.operations import ABANDONED_AFTER, ensure_no_operation
from admin_api.services.licensing.plans import ensure_room_for_source
from admin_api.services.licensing.resources import count_enabled_sources
from admin_api.services.tenants.instance import instance_error
from admin_api.services.tenants.status import ensure_active

logger = get_logger(__name__)


async def _lock_active_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    tenant = await ensure_no_operation(session, tenant_id)
    ensure_active(tenant)
    return tenant


def _unfinished_error() -> ConflictError:
    return ConflictError(
        code=ErrorCode.CHANNEL_CHANGE_UNFINISHED,
        detail="Another change of this channel has not finished",
    )


def _not_selected() -> NotFoundError:
    return NotFoundError(
        code=ErrorCode.CHANNEL_NOT_SELECTED, detail="The tenant does not have this channel"
    )


def _cancel(change: ChannelChange) -> None:
    change.status = ChannelChangeStatus.CANCELLED
    change.finished_at = utcnow()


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
        raise _not_selected()
    total = await session.scalar(
        select(func.count()).select_from(TenantChannel).where(TenantChannel.tenant_id == tenant_id)
    )
    if total == 1:
        raise ConflictError(
            code=ErrorCode.LAST_CHANNEL, detail="A tenant needs at least one channel"
        )
    if current is not None:
        _cancel(current)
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


def _store_in_use() -> ConflictError:
    return ConflictError(
        code=ErrorCode.CHANNEL_STORE_IN_USE, detail="Another tenant is connected to this store"
    )


async def _admit_connection(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    channel: Channel,
    data: ConnectionData,
    expected_configured_at: datetime | None,
    stack: Any,
) -> tuple[ChannelConnection | None, ChannelChange | None]:
    """The connection that is replaced, and the change that did not finish and is left."""
    tenant = await _lock_active_tenant(session, tenant_id)
    current = (await unfinished_changes(session, tenant_id)).get(channel)
    if current is not None and (current.action, current.status) != (
        ChannelChangeAction.CONNECT,
        ChannelChangeStatus.INCOMPLETE,
    ):
        raise _unfinished_error()
    config = await get_source_config(session, tenant_id, channel)
    if await get_tenant_channel(session, tenant_id, channel) is None or config is None:
        raise _not_selected()
    connection = await get_connection(session, tenant_id, channel)
    if connection is not None:
        # The session may have read it before the lock.
        await session.refresh(connection)
    configured_at = connection.configured_at if connection else None
    if instant(configured_at) != instant(expected_configured_at):
        raise ConflictError(
            code=ErrorCode.STALE_DATA, detail="Somebody else changed the connection of this channel"
        )
    taken = await session.scalar(
        select(ChannelConnection.id).where(
            ChannelConnection.channel == channel,
            ChannelConnection.environment == data.environment,
            ChannelConnection.store_id == data.store_id,
            ChannelConnection.tenant_id != tenant_id,
        )
    )
    if taken is not None:
        raise _store_in_use()
    await ensure_can_enable(session, tenant=tenant, config=config, stack=stack)
    return connection, current


async def request_connect(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    channel: Channel,
    data: ConnectionData,
    expected_configured_at: datetime | None,
    actor: str,
    stack: Any,
    clients: ChannelClients,
) -> ChannelChange:
    """Nothing is stored until the channel accepts the credentials and the store."""

    async def admit() -> tuple[ChannelConnection | None, ChannelChange | None]:
        return await _admit_connection(
            session,
            tenant_id=tenant_id,
            channel=channel,
            data=data,
            expected_configured_at=expected_configured_at,
            stack=stack,
        )

    await admit()
    # Without the lock while the channel answers. What can change meanwhile is checked again.
    await session.commit()
    await check_data(clients, channel, data)
    connection, current = await admit()
    old_client = None
    if connection is not None and not data.describes(connection):
        # The notices of the previous store are stopped with its own credentials.
        try:
            old_client = await clients.load(connection)
        except IntegrationError as exc:
            logger.warning(
                "previous_credentials_not_read", tenant_id=str(tenant_id), error_code=exc.code
            )
    if current is not None:
        _cancel(current)
    config = await get_source_config(session, tenant_id, channel)
    assert config is not None
    if config.status == SourceConfigStatus.DISABLED:
        # It takes its place in the plan now. The worker enables it.
        config.status = SourceConfigStatus.PENDING_CREDENTIALS
    connection, unused, added = await write_connection(
        session,
        connection,
        tenant_id=tenant_id,
        channel=channel,
        data=data,
        secret_store=stack.secret_store,
    )
    try:
        await session.flush()
    except IntegrityError as exc:
        # Another tenant connected the same store at the same time.
        await session.rollback()
        await delete_secrets(stack.secret_store, added)
        raise _store_in_use() from exc
    change = await _queue(
        session,
        tenant_id=tenant_id,
        channel=channel,
        action=ChannelChangeAction.CONNECT,
        actor=actor,
    )
    if old_client is not None:
        try:
            await old_client.unregister()
        except ChannelError as exc:
            # The gateway refuses the notices of any store that is not the connected one.
            logger.warning(
                "previous_notices_not_stopped", tenant_id=str(tenant_id), error_code=exc.code
            )
    await delete_secrets(stack.secret_store, unused)
    return change


async def _count_open_orders(
    session: AsyncSession, tenant_id: uuid.UUID, channel: Channel, stack: Any
) -> int:
    try:
        instance, token = await medusa_context(session, tenant_id, stack)
        await session.commit()
        count: int = await stack.medusa.count_open_channel_orders(
            instance, channel.value, internal_token=token
        )
    except IntegrationError as exc:
        raise instance_error(exc) from exc
    return count


async def request_disconnect(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    channel: Channel,
    confirm_open_orders: bool,
    actor: str,
    stack: Any,
) -> ChannelChange:
    async def admit() -> ChannelChange | None:
        await _lock_active_tenant(session, tenant_id)
        current = (await unfinished_changes(session, tenant_id)).get(channel)
        if current is not None and current.action == ChannelChangeAction.DISCONNECT:
            return current
        if current is not None and (current.action, current.status) != (
            ChannelChangeAction.CONNECT,
            ChannelChangeStatus.INCOMPLETE,
        ):
            raise _unfinished_error()
        if await get_connection(session, tenant_id, channel) is None:
            raise ConflictError(
                code=ErrorCode.CHANNEL_NOT_CONNECTED, detail="The channel is not connected"
            )
        return current

    current = await admit()
    if current is not None and current.action == ChannelChangeAction.DISCONNECT:
        return current
    if not confirm_open_orders:
        await session.commit()
        if await _count_open_orders(session, tenant_id, channel, stack):
            raise ConflictError(
                code=ErrorCode.CHANNEL_ORDERS_OPEN,
                detail="The tenant has open orders of this channel",
            )
        current = await admit()
        if current is not None and current.action == ChannelChangeAction.DISCONNECT:
            return current
    if current is not None:
        _cancel(current)
        # It has to leave the unique index before the new one enters.
        await session.flush()
    return await _queue(
        session,
        tenant_id=tenant_id,
        channel=channel,
        action=ChannelChangeAction.DISCONNECT,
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
        raise _not_selected()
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
