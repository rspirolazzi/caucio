"""Registration of tenants in the notifications gateway.

The license operations call suspend_tenant and reactivate_tenant in their own transaction
and handle the tracking route in a step. Credentials and history are kept while a tenant
is suspended.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import NotFoundError
from admin_api.db.base import utcnow
from admin_api.domain.notifications import NotificationChannel, NotificationTenant
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import medusa_internal_url
from admin_api.services.notifications.gateway import integration_identifier, token_hash


async def register_tenant(session: AsyncSession, *, tenant_id: uuid.UUID, token: str) -> None:
    """Idempotent. Registering again only replaces the token."""
    row = await session.get(NotificationTenant, tenant_id)
    if row is None:
        session.add(NotificationTenant(tenant_id=tenant_id, token_hash=token_hash(token)))
    else:
        row.token_hash = token_hash(token)
    await session.flush()


async def unregister_tenant(session: AsyncSession, *, tenant_id: uuid.UUID, novu: Any) -> None:
    """Revoke the token first, then delete the tenant's credentials from Novu."""
    row = await session.get(NotificationTenant, tenant_id)
    if row is not None:
        await session.delete(row)
        await session.commit()
    if not novu.configured:
        return
    for channel in NotificationChannel:
        await novu.delete_integration(integration_identifier(tenant_id, channel.value))


async def sync_tracking_route(session: AsyncSession, *, tenant: Tenant, stack: Any) -> None:
    """Publish the tracking API of an active tenant and remove it in any other case."""
    registration = await session.get(NotificationTenant, tenant.id, populate_existing=True)
    if (
        tenant.status == TenantStatus.ACTIVE
        and registration is not None
        and registration.suspended_at is None
    ):
        await stack.traefik.upsert_tracking_route(
            tenant_slug=tenant.slug, upstream_url=medusa_internal_url(tenant.slug)
        )
    else:
        await stack.traefik.delete_tracking_route(tenant.slug)


async def _registration(session: AsyncSession, tenant_id: uuid.UUID) -> NotificationTenant:
    row = await session.get(NotificationTenant, tenant_id)
    if row is None:
        raise NotFoundError(detail="The tenant is not registered for notifications")
    return row


async def suspend_tenant(session: AsyncSession, *, tenant_id: uuid.UUID) -> None:
    row = await _registration(session, tenant_id)
    if row.suspended_at is None:
        row.suspended_at = utcnow()
        await session.flush()


async def reactivate_tenant(session: AsyncSession, *, tenant_id: uuid.UUID) -> None:
    row = await _registration(session, tenant_id)
    if row.suspended_at is not None:
        row.suspended_at = None
        row.reactivated_at = utcnow()
        await session.flush()
