from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import Settings
from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.provisioning import (
    ProvisioningAttempt,
    ResourceType,
    SecretReference,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import ExternalRef, IntegrationError, ProvisioningContext
from admin_api.services.ingestion.channel_profiles import get_channel_profile
from admin_api.services.ingestion.source_config import (
    ensure_source_config,
    get_source_config,
)
from admin_api.services.provisioning.state import (
    ensure_secret,
    get_resource,
    get_secret_reference,
)


async def _latest_attempt(
    session: AsyncSession, tenant_id: uuid.UUID
) -> ProvisioningAttempt | None:
    result = await session.execute(
        select(ProvisioningAttempt)
        .where(ProvisioningAttempt.tenant_id == tenant_id)
        .order_by(ProvisioningAttempt.created_at.desc())
    )
    return result.scalars().first()


def _context(tenant: Tenant, attempt: ProvisioningAttempt) -> ProvisioningContext:
    return ProvisioningContext(
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        slug=tenant.slug,
        tenant_name=tenant.name,
        country_code=tenant.country_code,
        plan_code=tenant.plan_code,
        channels=tuple(channel.channel for channel in tenant.channels),
        platform_domain="",
    )


async def _read_secret(
    session: AsyncSession,
    *,
    attempt_id: uuid.UUID,
    secret_name: str,
    stack: Any,
) -> str | None:
    row = await get_secret_reference(
        session, attempt_id=attempt_id, secret_name=secret_name
    )
    if row is None:
        return None
    try:
        return await stack.secret_store.read(row.store_reference)
    except IntegrationError:
        return None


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
    row = result.scalars().first()
    if row is None:
        return None
    try:
        return await stack.secret_store.read(row.store_reference)
    except IntegrationError:
        return None


async def reconcile_routes(
    session: AsyncSession, *, tenant: Tenant, stack: Any
) -> int:
    result = await session.execute(
        select(ChannelSourceConfig).where(ChannelSourceConfig.tenant_id == tenant.id)
    )
    changed = 0
    for config in result.scalars().all():
        publish = (
            tenant.status == TenantStatus.ACTIVE
            and config.status == SourceConfigStatus.CONFIGURED
        )
        if publish:
            await stack.traefik.upsert_route(
                tenant_slug=tenant.slug,
                channel=config.channel.value,
                source_url=config.source_url,
                route_name=config.route_name,
            )
        else:
            await stack.traefik.delete_route(config.route_name)
        changed += 1
    return changed


async def reconcile_tenant_ingestion(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    stack: Any,
    settings: Settings,
) -> dict[str, int]:
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        return {"channels": 0, "routes": 0}
    await reconcile_routes(session, tenant=tenant, stack=stack)
    if tenant.status != TenantStatus.ACTIVE:
        await session.commit()
        return {"channels": 0, "routes": 0}
    attempt = await _latest_attempt(session, tenant_id)
    if attempt is None:
        return {"channels": 0, "routes": 0}
    project_row = await get_resource(
        session,
        attempt_id=attempt.id,
        resource_type=ResourceType.CONVOY_PROJECT,
        resource_key="project",
    )
    n8n_row = await get_resource(
        session,
        attempt_id=attempt.id,
        resource_type=ResourceType.N8N_PROJECT,
        resource_key="project",
    )
    if project_row is None or n8n_row is None:
        return {"channels": 0, "routes": 0}
    ctx = _context(tenant, attempt)
    project = ExternalRef(project_row.external_id or "")
    n8n_project = ExternalRef(n8n_row.external_id or "")
    project_token = await _project_token(session, tenant_id, stack)
    if project_token is None:
        maybe_project = await stack.convoy.ensure_project(ctx)
        project_token = maybe_project.metadata.get("project_api_key")
        if project_token:
            await ensure_secret(
                session,
                tenant_id=tenant_id,
                attempt_id=attempt.id,
                secret_store=stack.secret_store,
                secret_name="convoy_project_api_key",
                value=str(project_token),
            )
    credential_id = (n8n_row.resource_metadata or {}).get("credential_id")
    if not credential_id:
        token = await _read_secret(
            session,
            attempt_id=attempt.id,
            secret_name="medusa_internal_token",
            stack=stack,
        )
        if token:
            credential = await stack.n8n.ensure_credential(
                n8n_project,
                ctx,
                name=f"medusa-{tenant.slug}",
                header_name=settings.medusa_internal_token_header,
                token=token,
            )
            credential_id = credential.external_id
    channels = 0
    for channel_link in tenant.channels:
        channel = channel_link.channel
        config = await get_source_config(session, tenant_id, channel)
        if config is not None:
            if credential_id:
                await _ensure_source_for_channel(
                    session,
                    tenant=tenant,
                    attempt=attempt,
                    stack=stack,
                    settings=settings,
                    ctx=ctx,
                    channel=channel,
                    project=project,
                    n8n_project=n8n_project,
                    project_token=project_token,
                    credential_id=str(credential_id),
                )
            channels += 1
            continue
        await _ensure_source_for_channel(
            session,
            tenant=tenant,
            attempt=attempt,
            stack=stack,
            settings=settings,
            ctx=ctx,
            channel=channel,
            project=project,
            n8n_project=n8n_project,
            project_token=project_token,
            credential_id=str(credential_id) if credential_id else None,
        )
        channels += 1
    await session.commit()
    return {"channels": channels, "routes": 0}


async def _ensure_source_for_channel(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    settings: Settings,
    ctx: ProvisioningContext,
    channel: Channel,
    project: ExternalRef,
    n8n_project: ExternalRef,
    project_token: str | None,
    credential_id: str | None,
) -> ChannelSourceConfig:
    endpoint_secret = await _read_secret(
        session,
        attempt_id=attempt.id,
        secret_name=f"convoy_endpoint_secret:{channel.value}",
        stack=stack,
    )
    if endpoint_secret is None:
        row = await ensure_secret(
            session,
            tenant_id=tenant.id,
            attempt_id=attempt.id,
            secret_store=stack.secret_store,
            secret_name=f"convoy_endpoint_secret:{channel.value}",
        )
        endpoint_secret = await stack.secret_store.read(row.store_reference)
    workflow_ref = await stack.n8n.ensure_workflow(
        n8n_project,
        channel,
        ctx,
        credential_ref=ExternalRef(credential_id) if credential_id else None,
        parameters={"convoy_endpoint_secret": endpoint_secret},
    )
    webhook_path = (workflow_ref.metadata or {}).get(
        "webhook_path", f"webhooks/{ctx.slug}/{channel.value}"
    )
    endpoint_ref = await stack.convoy.ensure_endpoint(
        project,
        channel,
        ctx=ctx,
        webhook_url=f"{settings.n8n_webhook_base}/webhook/{webhook_path}",
        endpoint_secret=endpoint_secret,
        project_token=project_token,
    )
    source_config = await get_source_config(session, tenant.id, channel)
    hmac_secret = None
    if source_config and source_config.hmac_secret_ref:
        try:
            hmac_secret = await stack.secret_store.read(source_config.hmac_secret_ref)
        except IntegrationError:
            hmac_secret = None
    source_ref = await stack.convoy.ensure_source(
        project,
        channel,
        ctx=ctx,
        profile=get_channel_profile(channel),
        hmac_secret=hmac_secret,
        project_token=project_token,
    )
    subscription_ref = await stack.convoy.ensure_subscription(
        project,
        source_ref,
        endpoint_ref,
        channel,
        ctx=ctx,
        retry_policy=get_channel_profile(channel).retry_policy,
        project_token=project_token,
    )
    endpoint_secret_row = await get_secret_reference(
        session,
        attempt_id=attempt.id,
        secret_name=f"convoy_endpoint_secret:{channel.value}",
    )
    return await ensure_source_config(
        session,
        tenant=tenant,
        channel=channel,
        convoy_project_id=project.external_id,
        source_ref=source_ref,
        endpoint_ref=endpoint_ref,
        subscription_ref=subscription_ref,
        workflow_ref=workflow_ref,
        endpoint_secret_ref=endpoint_secret_row.store_reference if endpoint_secret_row else None,
        settings=settings,
    )


async def reconcile_active_tenants(
    session: AsyncSession, *, stack: Any, settings: Settings
) -> list[str]:
    result = await session.execute(select(Tenant.id).where(Tenant.status == TenantStatus.ACTIVE))
    ids: list[str] = []
    for tenant_id in result.scalars().all():
        await reconcile_tenant_ingestion(
            session, tenant_id=tenant_id, stack=stack, settings=settings
        )
        ids.append(str(tenant_id))
    return ids
