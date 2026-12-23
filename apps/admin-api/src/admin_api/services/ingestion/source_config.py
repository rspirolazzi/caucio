from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import Settings
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel, CredentialStatus
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.provisioning import SecretReference
from admin_api.domain.tenant import Tenant, TenantChannel
from admin_api.integrations.protocols import ExternalRef, IntegrationError
from admin_api.services.ingestion.channel_profiles import get_channel_profile


def public_webhook_url(settings: Settings, tenant_slug: str, channel: Channel) -> str:
    return f"{settings.webhooks_public_base_url}/webhooks/{tenant_slug}/{channel.value}"


def route_name_for(tenant_slug: str, channel: Channel) -> str:
    return f"webhook-{tenant_slug}-{channel.value}"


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
    profile = get_channel_profile(channel)
    config = await get_source_config(session, tenant.id, channel)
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
        config.verifier_profile = profile.public_verifier_profile()
        config.verifier_profile_version = profile.profile_version
        config.idempotency_key_locations = list(profile.idempotency_key_locations)
        config.retry_policy = dict(profile.retry_policy)
    await session.flush()
    return config


async def _project_token(
    session: AsyncSession, tenant_id: uuid.UUID, stack: Any
) -> str | None:
    result = await session.execute(
        select(SecretReference)
        .where(
            SecretReference.tenant_id == tenant_id,
            SecretReference.secret_name == "convoy_project_api_key",
            SecretReference.status == "active",
        )
        .order_by(SecretReference.created_at.desc())
    )
    secret = result.scalars().first()
    if secret is None:
        return None
    try:
        return await stack.secret_store.read(secret.store_reference)
    except IntegrationError:
        return None


async def configure_channel_source(
    session: AsyncSession,
    *,
    tenant: Tenant,
    channel: Channel,
    hmac_secret: str,
    stack: Any,
    settings: Settings,
) -> ChannelSourceConfig:
    config = await get_source_config_or_404(session, tenant.id, channel)
    tenant_channel = await get_tenant_channel(session, tenant.id, channel)
    if tenant_channel is None:
        raise IntegrationError("CHANNEL_NOT_SELECTED", "Channel is not selected for this tenant")
    profile = get_channel_profile(channel)
    project_token = await _project_token(session, tenant.id, stack)
    try:
        secret_ref = await stack.secret_store.put(
            f"channel_hmac_secret:{tenant.id}:{channel.value}", hmac_secret
        )
        await stack.convoy.update_source(
            ExternalRef(config.convoy_project_id),
            config.source_id,
            profile=profile,
            hmac_secret=hmac_secret,
            project_token=project_token,
        )
        config.hmac_secret_ref = secret_ref.store_reference
        config.status = SourceConfigStatus.CONFIGURED
        config.configured_at = utcnow()
        tenant_channel.credential_status = CredentialStatus.CONFIGURED
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return config


async def disable_channel_source(
    session: AsyncSession, *, tenant: Tenant, channel: Channel, stack: Any
) -> ChannelSourceConfig:
    config = await get_source_config_or_404(session, tenant.id, channel)
    config.status = SourceConfigStatus.DISABLED
    await session.commit()
    return config


async def enable_channel_source(
    session: AsyncSession, *, tenant: Tenant, channel: Channel, stack: Any
) -> ChannelSourceConfig:
    config = await get_source_config_or_404(session, tenant.id, channel)
    if not config.hmac_secret_ref:
        raise IntegrationError(
            "CHANNEL_HMAC_NOT_CONFIGURED", "Channel HMAC secret is not configured"
        )
    config.status = SourceConfigStatus.CONFIGURED
    await session.commit()
    return config
