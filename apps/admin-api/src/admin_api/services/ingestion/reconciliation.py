from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from admin_api.core.config import Settings
from admin_api.domain.channels import Channel
from admin_api.domain.connections import CURRENCIES
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.provisioning import (
    ProvisioningAttempt,
    ResourceType,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import (
    ExternalRef,
    IntegrationError,
    ProvisioningContext,
    medusa_internal_url,
)
from admin_api.services.channels.queries import unfinished_changes
from admin_api.services.connections.credentials import get_connection
from admin_api.services.ingestion.channel_profiles import TEST_FORMAT, current_profile
from admin_api.services.ingestion.source_config import (
    ensure_source_config,
    get_source_config,
    publish_channel_route,
    uses_gateway,
)
from admin_api.services.licensing.locks import tenant_lock
from admin_api.services.licensing.operations import TRANSITIONAL
from admin_api.services.notifications.lifecycle import sync_tracking_route
from admin_api.services.provisioning.state import (
    endpoint_secret_name,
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


def tenant_context(tenant: Tenant, attempt: ProvisioningAttempt) -> ProvisioningContext:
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


PUBLISHED = {TenantStatus.ACTIVE, TenantStatus.SUSPENDED}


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


async def reconcile_routes(
    session: AsyncSession, *, tenant: Tenant, stack: Any
) -> int:
    result = await session.execute(
        select(ChannelSourceConfig).where(ChannelSourceConfig.tenant_id == tenant.id)
    )
    changed = 0
    for config in result.scalars().all():
        if uses_gateway(config):
            # Rappi asks if the store is available, and it has to be told that it is not.
            publish = tenant.status in PUBLISHED
        else:
            publish = (
                tenant.status == TenantStatus.ACTIVE
                and config.status == SourceConfigStatus.CONFIGURED
            )
        if publish:
            await publish_channel_route(stack, tenant_slug=tenant.slug, config=config)
        else:
            await stack.traefik.delete_route(config.route_name)
        changed += 1
    await sync_tracking_route(session, tenant=tenant, stack=stack)
    if tenant.status in PUBLISHED:
        # Also while suspended, so that the application can explain it.
        await stack.traefik.upsert_user_panel_route(
            tenant_slug=tenant.slug, upstream_url=medusa_internal_url(tenant.slug)
        )
    return changed


@asynccontextmanager
async def _exclusive_tenant(
    session: AsyncSession, tenant_id: uuid.UUID
) -> AsyncIterator[Tenant | None]:
    """The tenant as it is once no license operation is changing it.

    None if an operation is unfinished: it owns the routes and workflows, and what it already
    changed must not be undone here.
    """
    engine = session.bind
    assert isinstance(engine, AsyncEngine)
    # Do not keep a transaction open while waiting.
    await session.commit()
    async with tenant_lock(engine, tenant_id):
        tenant = await session.get(Tenant, tenant_id, populate_existing=True)
        yield None if tenant is None or tenant.status in TRANSITIONAL else tenant


async def sync_tenant_routes(session: AsyncSession, *, tenant_id: uuid.UUID, stack: Any) -> int:
    async with _exclusive_tenant(session, tenant_id) as tenant:
        if tenant is None:
            return 0
        changed = await reconcile_routes(session, tenant=tenant, stack=stack)
        await session.commit()
        return changed


async def reconcile_tenant_ingestion(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    stack: Any,
    settings: Settings,
) -> dict[str, int]:
    async with _exclusive_tenant(session, tenant_id) as tenant:
        if tenant is None:
            return {"channels": 0, "routes": 0}
        return await _reconcile_tenant(session, tenant=tenant, stack=stack, settings=settings)


async def _reconcile_tenant(
    session: AsyncSession, *, tenant: Tenant, stack: Any, settings: Settings
) -> dict[str, int]:
    tenant_id = tenant.id
    await reconcile_routes(session, tenant=tenant, stack=stack)
    if tenant.status != TenantStatus.ACTIVE:
        await session.commit()
        return {"channels": 0, "routes": 0}
    attempt = await _latest_attempt(session, tenant_id)
    if attempt is None:
        return {"channels": 0, "routes": 0}
    resources = await shared_resources(
        session, tenant=tenant, attempt=attempt, stack=stack, settings=settings
    )
    if resources is None:
        return {"channels": 0, "routes": 0}
    project, credential_id = resources
    # Their own task creates and deletes what they need.
    changing = await unfinished_changes(session, tenant_id)
    channels = 0
    for channel_link in tenant.channels:
        channel = channel_link.channel
        if channel in changing:
            continue
        if credential_id or await get_source_config(session, tenant_id, channel) is None:
            await ensure_channel(
                session,
                tenant=tenant,
                attempt=attempt,
                stack=stack,
                settings=settings,
                channel=channel,
                project=project,
                credential_id=credential_id,
            )
        channels += 1
    await session.commit()
    return {"channels": channels, "routes": 0}


async def shared_resources(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    settings: Settings,
) -> tuple[ExternalRef, str | None] | None:
    """The Convoy project and the n8n credential that every channel of the tenant uses."""
    project_row = await get_resource(
        session,
        attempt_id=attempt.id,
        resource_type=ResourceType.CONVOY_PROJECT,
        resource_key="project",
    )
    if project_row is None:
        return None
    project = ExternalRef(project_row.external_id or "")
    credential_row = await get_resource(
        session,
        attempt_id=attempt.id,
        resource_type=ResourceType.N8N_CREDENTIAL,
        resource_key="credential",
    )
    credential_id = credential_row.external_id if credential_row else None
    if not credential_id:
        token = await _read_secret(
            session,
            attempt_id=attempt.id,
            secret_name="medusa_internal_token",
            stack=stack,
        )
        if token:
            credential = await stack.n8n.ensure_credential(
                tenant_context(tenant, attempt), header_name=settings.medusa_internal_token_header, token=token
            )
            credential_id = credential.external_id
    return project, str(credential_id) if credential_id else None


def _nothing() -> None:
    return None


async def _connection_values(
    session: AsyncSession, tenant: Tenant, channel: Channel, settings: Settings
) -> str:
    """What the translator of a real channel needs to know. None of it is secret."""
    connection = await get_connection(session, tenant.id, channel)
    if connection is None:
        raise IntegrationError("CHANNEL_NOT_CONNECTED", "The channel has no connection")
    minutes = {
        Channel.RAPPI: settings.rappi_answer_minutes,
        Channel.PEDIDOSYA: settings.pedidosya_answer_minutes,
    }
    return json.dumps(
        {
            "store_id": connection.store_id,
            "chain_id": connection.chain_id,
            "currency": CURRENCIES.get(connection.country),
            "answer_minutes": minutes[channel],
        }
    )


async def ensure_channel(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    settings: Settings,
    channel: Channel,
    project: ExternalRef,
    credential_id: str | None,
    on_convoy: Callable[[], None] = _nothing,
    on_save: Callable[[], None] = _nothing,
) -> ChannelSourceConfig:
    """Create or repair everything that a channel needs.

    The callbacks tell which part comes next, so that the caller can name the one that failed.
    """
    ctx = tenant_context(tenant, attempt)
    endpoint_secret = await _read_secret(
        session,
        attempt_id=attempt.id,
        secret_name=endpoint_secret_name(channel),
        stack=stack,
    )
    if endpoint_secret is None:
        row = await ensure_secret(
            session,
            tenant_id=tenant.id,
            attempt_id=attempt.id,
            secret_store=stack.secret_store,
            secret_name=endpoint_secret_name(channel),
        )
        endpoint_secret = await stack.secret_store.read(row.store_reference)
    source_config = await get_source_config(session, tenant.id, channel)
    if source_config:
        # Somebody can change the secret or the format in another session.
        await session.refresh(source_config)
    profile = current_profile(channel, source_config)
    parameters = {"convoy_endpoint_secret": endpoint_secret}
    if profile.profile_version != TEST_FORMAT:
        parameters["connection"] = await _connection_values(session, tenant, channel, settings)
    workflow_ref = await stack.n8n.ensure_workflow(
        channel,
        ctx,
        profile=profile,
        credential_ref=ExternalRef(credential_id) if credential_id else None,
        parameters=parameters,
    )
    webhook_path = (workflow_ref.metadata or {}).get(
        "webhook_path", f"webhooks/{ctx.slug}/{channel.value}"
    )
    on_convoy()
    endpoint_ref = await stack.convoy.ensure_endpoint(
        project,
        channel,
        ctx=ctx,
        webhook_url=f"{settings.n8n_webhook_base}/webhook/{webhook_path}",
        endpoint_secret=endpoint_secret,
    )
    hmac_secret = None
    if source_config:
        # The previous secret is deleted when somebody loads another one.
        await session.refresh(source_config)
    if source_config and source_config.hmac_secret_ref:
        try:
            hmac_secret = await stack.secret_store.read(source_config.hmac_secret_ref)
        except IntegrationError:
            hmac_secret = None
    source_ref = await stack.convoy.ensure_source(
        project,
        channel,
        ctx=ctx,
        profile=profile,
        hmac_secret=hmac_secret,
    )
    subscription_ref = await stack.convoy.ensure_subscription(
        project,
        source_ref,
        endpoint_ref,
        channel,
        ctx=ctx,
        retry_policy=profile.retry_policy,
    )
    on_save()
    endpoint_secret_row = await get_secret_reference(
        session,
        attempt_id=attempt.id,
        secret_name=endpoint_secret_name(channel),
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
    await stack.traefik.upsert_tracking_page_route()
    result = await session.execute(select(Tenant.id).where(Tenant.status.in_(PUBLISHED)))
    ids: list[str] = []
    for tenant_id in result.scalars().all():
        await reconcile_tenant_ingestion(
            session, tenant_id=tenant_id, stack=stack, settings=settings
        )
        ids.append(str(tenant_id))
    return ids
