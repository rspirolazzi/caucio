from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import Settings
from admin_api.core.errors import ConflictError, ErrorCode
from admin_api.core.logging import get_logger
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel, CredentialStatus
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.tenant import Tenant, TenantChannel
from admin_api.integrations.channels.rappi import WEBHOOK_EVENTS
from admin_api.integrations.protocols import ExternalRef, IntegrationError, medusa_internal_url
from admin_api.services.channels.queries import unfinished_changes
from admin_api.services.connections.credentials import get_connection
from admin_api.services.ingestion.channel_profiles import current_profile
from admin_api.services.licensing.operations import ensure_no_operation
from admin_api.services.licensing.plans import ensure_room_for_source
from admin_api.services.licensing.resources import count_enabled_sources

logger = get_logger(__name__)


def instant(value: datetime | None) -> datetime | None:
    """SQLite returns the dates without a time zone."""
    return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def public_webhook_url(settings: Settings, tenant_slug: str, channel: Channel) -> str:
    return f"{settings.webhooks_public_base_url}/webhooks/{tenant_slug}/{channel.value}"


def route_name_for(tenant_slug: str, channel: Channel) -> str:
    return f"webhook-{tenant_slug}-{channel.value}"


def uses_gateway(config: ChannelSourceConfig) -> bool:
    return current_profile(config.channel, config).through_gateway


async def publish_channel_route(
    stack: Any, *, tenant_slug: str, config: ChannelSourceConfig
) -> None:
    if uses_gateway(config):
        await stack.traefik.upsert_gateway_route(
            tenant_slug=tenant_slug,
            channel=config.channel.value,
            events=WEBHOOK_EVENTS.values(),
            route_name=config.route_name,
        )
        return
    await stack.traefik.upsert_route(
        tenant_slug=tenant_slug,
        channel=config.channel.value,
        source_url=config.source_url,
        route_name=config.route_name,
    )


async def publish_tenant_routes(
    stack: Any, *, tenant_slug: str, configs: Iterable[ChannelSourceConfig], tracking: bool
) -> None:
    """For a reactivation: the regular synchronization only publishes active tenants."""
    for config in configs:
        if uses_gateway(config) or config.status == SourceConfigStatus.CONFIGURED:
            await publish_channel_route(stack, tenant_slug=tenant_slug, config=config)
    if tracking:
        await stack.traefik.upsert_tracking_route(
            tenant_slug=tenant_slug, upstream_url=medusa_internal_url(tenant_slug)
        )


async def get_source_config(
    session: AsyncSession, tenant_id: uuid.UUID, channel: Channel
) -> ChannelSourceConfig | None:
    result = await session.execute(
        select(ChannelSourceConfig).where(
            ChannelSourceConfig.tenant_id == tenant_id,
            ChannelSourceConfig.channel == channel,
        )
    )
    return result.scalars().first()


async def get_source_config_or_404(
    session: AsyncSession, tenant_id: uuid.UUID, channel: Channel
) -> ChannelSourceConfig:
    config = await get_source_config(session, tenant_id, channel)
    if config is None:
        raise IntegrationError("SOURCE_CONFIG_NOT_FOUND", "Channel source configuration not found")
    return config


async def get_tenant_channel(
    session: AsyncSession, tenant_id: uuid.UUID, channel: Channel
) -> TenantChannel | None:
    result = await session.execute(
        select(TenantChannel).where(
            TenantChannel.tenant_id == tenant_id,
            TenantChannel.channel == channel,
        )
    )
    return result.scalars().first()


async def ensure_source_config(
    session: AsyncSession,
    *,
    tenant: Tenant,
    channel: Channel,
    convoy_project_id: str,
    source_ref: ExternalRef,
    endpoint_ref: ExternalRef,
    subscription_ref: ExternalRef,
    workflow_ref: ExternalRef,
    endpoint_secret_ref: str | None,
    settings: Settings,
) -> ChannelSourceConfig:
    template_version = workflow_ref.metadata.get("template_version")
    config = await get_source_config(session, tenant.id, channel)
    profile = current_profile(channel, config)
    if config is None:
        config = ChannelSourceConfig(
            tenant_id=tenant.id,
            channel=channel,
            convoy_project_id=convoy_project_id,
            source_id=source_ref.external_id,
            source_url=str(source_ref.metadata.get("url") or ""),
            public_url=public_webhook_url(settings, tenant.slug, channel),
            route_name=route_name_for(tenant.slug, channel),
            endpoint_id=endpoint_ref.external_id,
            subscription_id=subscription_ref.external_id,
            n8n_workflow_id=workflow_ref.external_id,
            endpoint_secret_ref=endpoint_secret_ref,
            template_version=template_version,
            verifier_profile=profile.public_verifier_profile(),
            verifier_profile_version=profile.profile_version,
            idempotency_key_locations=list(profile.idempotency_key_locations),
            retry_policy=dict(profile.retry_policy),
            status=SourceConfigStatus.PENDING_CREDENTIALS,
        )
        session.add(config)
    else:
        config.convoy_project_id = convoy_project_id
        config.source_id = source_ref.external_id
        config.source_url = str(source_ref.metadata.get("url") or config.source_url or "")
        config.public_url = public_webhook_url(settings, tenant.slug, channel)
        config.route_name = route_name_for(tenant.slug, channel)
        config.endpoint_id = endpoint_ref.external_id
        config.subscription_id = subscription_ref.external_id
        config.n8n_workflow_id = workflow_ref.external_id
        config.endpoint_secret_ref = endpoint_secret_ref
        config.template_version = template_version or config.template_version
        config.verifier_profile = profile.public_verifier_profile()
        config.verifier_profile_version = profile.profile_version
        config.idempotency_key_locations = list(profile.idempotency_key_locations)
        config.retry_policy = dict(profile.retry_policy)
    await session.flush()
    return config


async def _settled_channel(
    session: AsyncSession, tenant_id: uuid.UUID, channel: Channel
) -> tuple[ChannelSourceConfig, TenantChannel]:
    """The caller keeps the row of the tenant locked, so no change can start meanwhile."""
    if channel in await unfinished_changes(session, tenant_id):
        raise ConflictError(
            code=ErrorCode.CHANNEL_CHANGE_UNFINISHED,
            detail="Another change of the channel has not finished",
        )
    config = await get_source_config_or_404(session, tenant_id, channel)
    tenant_channel = await get_tenant_channel(session, tenant_id, channel)
    if tenant_channel is None:
        raise IntegrationError("CHANNEL_NOT_SELECTED", "Channel is not selected for this tenant")
    return config, tenant_channel


async def ensure_can_enable(
    session: AsyncSession, *, tenant: Tenant, config: ChannelSourceConfig, stack: Any
) -> None:
    # The other statuses already count for the limit.
    if config.status == SourceConfigStatus.DISABLED:
        enabled = await count_enabled_sources(session, tenant.id)
        await ensure_room_for_source(tenant, enabled=enabled, stack=stack)


async def configure_channel_source(
    session: AsyncSession,
    *,
    tenant: Tenant,
    channel: Channel,
    hmac_secret: str,
    stack: Any,
    settings: Settings,
    check_configured_at: bool = False,
    expected_configured_at: datetime | None = None,
) -> ChannelSourceConfig:
    """The expected date is the one that the operator saw. Null if there was no secret yet."""
    tenant = await ensure_no_operation(session, tenant.id)
    config, tenant_channel = await _settled_channel(session, tenant.id, channel)
    if await get_connection(session, tenant.id, channel) is not None:
        raise ConflictError(
            code=ErrorCode.CHANNEL_CONNECTED,
            detail="The secret of a connected channel is part of its connection",
        )
    if check_configured_at:
        # The session may have read it before the lock.
        await session.refresh(config)
        if instant(config.configured_at) != instant(expected_configured_at):
            raise ConflictError(
                code=ErrorCode.STALE_DATA,
                detail="Somebody else changed the secret of this channel",
            )
    await ensure_can_enable(session, tenant=tenant, config=config, stack=stack)
    profile = current_profile(channel, config)
    previous_ref = config.hmac_secret_ref
    try:
        secret_ref = await stack.secret_store.put(
            f"channel_hmac_secret:{tenant.id}:{channel.value}", hmac_secret
        )
        await stack.convoy.update_source(
            ExternalRef(config.convoy_project_id),
            config.source_id,
            profile=profile,
            hmac_secret=hmac_secret,
        )
        config.hmac_secret_ref = secret_ref.store_reference
        config.status = SourceConfigStatus.CONFIGURED
        config.configured_at = utcnow()
        tenant_channel.credential_status = CredentialStatus.CONFIGURED
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    if previous_ref and previous_ref != secret_ref.store_reference:
        # Otherwise nothing would know it, and it would stay after removing the channel.
        try:
            await stack.secret_store.delete(previous_ref)
        except Exception:  # noqa: BLE001
            logger.exception(
                "previous_secret_not_deleted", tenant_id=str(tenant.id), channel=channel.value
            )
    return config


async def disable_channel_source(
    session: AsyncSession, *, tenant: Tenant, channel: Channel, stack: Any
) -> ChannelSourceConfig:
    await ensure_no_operation(session, tenant.id)
    config, _ = await _settled_channel(session, tenant.id, channel)
    config.status = SourceConfigStatus.DISABLED
    await session.commit()
    return config


async def enable_channel_source(
    session: AsyncSession, *, tenant: Tenant, channel: Channel, stack: Any
) -> ChannelSourceConfig:
    tenant = await ensure_no_operation(session, tenant.id)
    config, _ = await _settled_channel(session, tenant.id, channel)
    if not config.hmac_secret_ref:
        raise IntegrationError(
            "CHANNEL_HMAC_NOT_CONFIGURED", "Channel HMAC secret is not configured"
        )
    await ensure_can_enable(session, tenant=tenant, config=config, stack=stack)
    config.status = SourceConfigStatus.CONFIGURED
    await session.commit()
    return config
