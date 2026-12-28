"""Enable notifications in tenants created before the gateway existed."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import Settings
from admin_api.core.logging import get_logger
from admin_api.domain.provisioning import (
    AttemptStatus,
    ProvisioningAttempt,
    ResourceStatus,
    ResourceType,
    TenantResource,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import ExternalRef, IntegrationError
from admin_api.services.ingestion.reconciliation import sync_tenant_routes
from admin_api.services.notifications.lifecycle import register_tenant
from admin_api.services.provisioning.orchestrator import (
    GATEWAY_TOKEN_SECRET,
    NOTIFICATION_SECRETS,
    build_context,
    build_medusa_spec,
)
from admin_api.services.provisioning.state import ensure_secret, upsert_resource

logger = get_logger(__name__)


@dataclass
class EnablementSummary:
    enabled: list[str] = field(default_factory=list)
    # Tenants whose container was not touched, with the reason.
    skipped: dict[str, str] = field(default_factory=dict)
    # The run stops at the first failed replacement: the cause can affect every tenant.
    failed: dict[str, str] = field(default_factory=dict)


async def _pending_tenants(session: AsyncSession) -> list[uuid.UUID]:
    enabled = select(TenantResource.tenant_id).where(
        TenantResource.resource_type == ResourceType.NOTIFICATIONS,
        TenantResource.status == ResourceStatus.READY,
    )
    result = await session.execute(
        select(Tenant.id)
        .where(Tenant.status == TenantStatus.ACTIVE, Tenant.id.not_in(enabled))
        .order_by(Tenant.created_at)
    )
    return list(result.scalars().all())


async def _active_attempt(session: AsyncSession, tenant_id: uuid.UUID) -> ProvisioningAttempt:
    result = await session.execute(
        select(ProvisioningAttempt)
        .where(
            ProvisioningAttempt.tenant_id == tenant_id,
            ProvisioningAttempt.status == AttemptStatus.SUCCEEDED,
        )
        .order_by(ProvisioningAttempt.created_at.desc())
    )
    attempt = result.scalars().first()
    if attempt is None:
        raise IntegrationError("ATTEMPT_NOT_FOUND", "The tenant has no successful attempt")
    return attempt


async def enable_notifications(
    session: AsyncSession, *, stack: Any, settings: Settings
) -> EnablementSummary:
    """Replace the containers one at a time. A repeated run only handles pending tenants."""
    summary = EnablementSummary()
    for tenant_id in await _pending_tenants(session):
        key = str(tenant_id)
        # Loaded in each turn: a rollback expires the objects of the session.
        tenant = await session.get_one(Tenant, tenant_id, populate_existing=True)
        try:
            attempt = await _active_attempt(session, tenant.id)
            ctx = build_context(tenant, attempt, settings)
            for secret_name in NOTIFICATION_SECRETS:
                ref = await ensure_secret(
                    session,
                    tenant_id=tenant.id,
                    attempt_id=attempt.id,
                    secret_store=stack.secret_store,
                    secret_name=secret_name,
                )
                if secret_name == GATEWAY_TOKEN_SECRET:
                    token = await stack.secret_store.read(ref.store_reference)
                    await register_tenant(session, tenant_id=tenant.id, token=token)
            spec, internal_token = await build_medusa_spec(
                session, attempt=attempt, stack=stack, ctx=ctx, settings=settings
            )
            # Docker secrets cannot be read from another process. Every value is checked
            # before the running container is touched.
            for secret in spec.secret_environment.values():
                await stack.secret_store.read(secret.store_reference)
            await session.commit()
        except IntegrationError as exc:
            await session.rollback()
            summary.skipped[key] = exc.code
            logger.warning("notifications_enable_skipped", tenant_id=key, error_code=exc.code)
            continue

        try:
            instance: ExternalRef = await stack.medusa.ensure_instance(
                ctx, spec, internal_token=internal_token, replace_existing=True
            )
            await stack.medusa.run_bootstrap(instance)
        except Exception as exc:  # noqa: BLE001 - any failure must bring the old one back
            code = getattr(exc, "code", "CONTAINER_REPLACEMENT_FAILED")
            await stack.docker_runtime.restore_previous(spec.name)
            summary.failed[key] = str(code)
            logger.error("notifications_enable_failed", tenant_id=key, error_code=str(code))
            break
        await stack.docker_runtime.confirm_replacement(spec.name)
        await upsert_resource(
            session,
            tenant_id=tenant.id,
            attempt_id=attempt.id,
            resource_type=ResourceType.NOTIFICATIONS,
            resource_key="gateway",
            external_id=key,
        )
        await session.commit()
        await stack.traefik.upsert_tracking_page_route()
        await sync_tenant_routes(session, tenant_id=tenant.id, stack=stack)
        summary.enabled.append(key)
        logger.info("notifications_enabled", tenant_id=key)
    return summary
