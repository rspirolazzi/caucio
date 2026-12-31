from __future__ import annotations

import uuid

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.tenant import TenantChannel
from admin_api.integrations.protocols import ExternalRef
from admin_api.services.ingestion.channel_profiles import current_profile
from admin_api.services.provisioning.intake import latest_attempt
from admin_api.services.provisioning.state import get_resource_by_type


async def tenant_resource(
    session: AsyncSession, tenant_id: uuid.UUID, resource_type: str
) -> ExternalRef | None:
    attempt = await latest_attempt(session, tenant_id)
    if attempt is None:
        return None
    row = await get_resource_by_type(
        session, tenant_id=tenant_id, attempt_id=attempt.id, resource_type=resource_type
    )
    return ExternalRef(row.external_id) if row is not None and row.external_id else None


async def source_configs(session: AsyncSession, tenant_id: uuid.UUID) -> list[ChannelSourceConfig]:
    """Without the channels that are being removed: part of what they had may be gone."""
    result = await session.execute(
        select(ChannelSourceConfig)
        .join(
            TenantChannel,
            and_(
                TenantChannel.tenant_id == ChannelSourceConfig.tenant_id,
                TenantChannel.channel == ChannelSourceConfig.channel,
            ),
        )
        .where(ChannelSourceConfig.tenant_id == tenant_id)
        .order_by(ChannelSourceConfig.channel)
    )
    return list(result.scalars())


async def route_names(session: AsyncSession, tenant_id: uuid.UUID) -> list[str]:
    """What a suspension takes away: those of channel-gateway stay, and it answers by itself.

    Also of the channels that are being removed, because their route may still be there.
    """
    result = await session.scalars(
        select(ChannelSourceConfig)
        .where(ChannelSourceConfig.tenant_id == tenant_id)
        .order_by(ChannelSourceConfig.channel)
    )
    return [
        config.route_name
        for config in result
        if not current_profile(config.channel, config).through_gateway
    ]


async def count_enabled_sources(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    """Channels of the tenant, with or without credentials, except the disabled ones."""
    channels = await session.scalars(
        select(TenantChannel.channel).where(TenantChannel.tenant_id == tenant_id)
    )
    disabled = {
        config.channel
        for config in await source_configs(session, tenant_id)
        if config.status == SourceConfigStatus.DISABLED
    }
    return len(set(channels) - disabled)
