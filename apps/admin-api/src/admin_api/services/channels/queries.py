from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import ErrorCode, NotFoundError
from admin_api.domain.channel_changes import ChannelChange, ChannelChangeStatus
from admin_api.domain.channels import Channel

FINISHED = (ChannelChangeStatus.SUCCEEDED, ChannelChangeStatus.CANCELLED)
LISTED = 50


async def unfinished_changes(
    session: AsyncSession, tenant_id: uuid.UUID
) -> dict[Channel, ChannelChange]:
    """At most one for each channel."""
    result = await session.scalars(
        select(ChannelChange)
        .where(ChannelChange.tenant_id == tenant_id, ChannelChange.status.not_in(FINISHED))
        # Another transaction may have finished one that this session already read.
        .execution_options(populate_existing=True)
    )
    return {change.channel: change for change in result}


async def get_change(
    session: AsyncSession, *, tenant_id: uuid.UUID, change_id: uuid.UUID
) -> ChannelChange:
    change = await session.get(ChannelChange, change_id, populate_existing=True)
    if change is None or change.tenant_id != tenant_id:
        raise NotFoundError(
            code=ErrorCode.CHANNEL_CHANGE_NOT_FOUND, detail="Channel change not found"
        )
    return change


async def list_changes(session: AsyncSession, tenant_id: uuid.UUID) -> list[ChannelChange]:
    """The newest first. The unfinished ones are always included, however old they are."""
    unfinished = list((await unfinished_changes(session, tenant_id)).values())
    finished = await session.scalars(
        select(ChannelChange)
        .where(ChannelChange.tenant_id == tenant_id, ChannelChange.status.in_(FINISHED))
        .order_by(ChannelChange.created_at.desc(), ChannelChange.id.desc())
        .limit(LISTED - len(unfinished))
    )
    return sorted(
        [*unfinished, *finished], key=lambda change: (change.created_at, change.id), reverse=True
    )
