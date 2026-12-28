from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.logging import get_logger
from admin_api.domain.provisioning import PanelUserRole
from admin_api.domain.tenant import Tenant
from admin_api.integrations.protocols import ExternalRef, IntegrationError
from admin_api.schemas.tenant_users import (
    MAX_PANEL_USERS,
    PanelUser,
    PanelUserList,
    PanelUserWithPassword,
)
from admin_api.services.ingestion.order_states import medusa_context
from admin_api.services.operators.passwords import generate_temporary_password
from admin_api.services.provisioning.queries import get_tenant_or_404
from admin_api.services.tenants.instance import instance_error
from admin_api.services.tenants.status import ensure_active, ensure_provisioned

logger = get_logger(__name__)


@asynccontextmanager
async def _instance(
    session: AsyncSession, tenant: Tenant, stack: Any
) -> AsyncIterator[tuple[ExternalRef, str | None]]:
    """The users live in the instance of the tenant, which is the only one that keeps them."""
    try:
        yield await medusa_context(session, tenant.id, stack)
    except IntegrationError as exc:
        logger.warning("panel_users_failed", tenant_id=str(tenant.id), error_code=exc.code)
        raise instance_error(exc) from exc


async def list_tenant_users(
    session: AsyncSession, *, tenant_id: uuid.UUID, stack: Any
) -> PanelUserList:
    tenant = await get_tenant_or_404(session, tenant_id)
    ensure_provisioned(tenant)
    async with _instance(session, tenant, stack) as (instance, token):
        users = await stack.medusa.list_panel_users(instance, internal_token=token)
    return PanelUserList(
        limit=MAX_PANEL_USERS, items=[PanelUser.model_validate(user) for user in users]
    )


async def _active_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    tenant = await get_tenant_or_404(session, tenant_id)
    ensure_active(tenant)
    return tenant


def _with_password(user: dict[str, Any], password: str) -> PanelUserWithPassword:
    """The only place where the password leaves: it is not stored nor logged."""
    return PanelUserWithPassword.model_validate(
        {"user": user, "temporary_password": password, "expires_at": user["password_expires_at"]}
    )


async def create_tenant_user(
    session: AsyncSession, *, tenant_id: uuid.UUID, email: str, role: PanelUserRole, stack: Any
) -> PanelUserWithPassword:
    tenant = await _active_tenant(session, tenant_id)
    password = generate_temporary_password()
    async with _instance(session, tenant, stack) as (instance, token):
        # An older instance would replace the password of the user that has this email. It
        # cannot list them, so this rejects it.
        await stack.medusa.list_panel_users(instance, internal_token=token)
        user = await stack.medusa.create_panel_user(
            instance, email.lower(), role, password, internal_token=token
        )
    return _with_password(user, password)


async def change_tenant_user_role(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    role: PanelUserRole,
    expected_role: PanelUserRole,
    stack: Any,
) -> PanelUser:
    tenant = await _active_tenant(session, tenant_id)
    async with _instance(session, tenant, stack) as (instance, token):
        user = await stack.medusa.change_panel_user_role(
            instance, str(user_id), role, expected_role, internal_token=token
        )
    return PanelUser.model_validate(user)


async def revoke_tenant_user(
    session: AsyncSession, *, tenant_id: uuid.UUID, user_id: uuid.UUID, stack: Any
) -> None:
    tenant = await _active_tenant(session, tenant_id)
    async with _instance(session, tenant, stack) as (instance, token):
        # An older instance would take the identifier as an email and answer that it was deleted.
        await stack.medusa.list_panel_users(instance, internal_token=token)
        await stack.medusa.revoke_panel_user(instance, str(user_id), internal_token=token)


async def reset_tenant_user_password(
    session: AsyncSession, *, tenant_id: uuid.UUID, user_id: uuid.UUID, stack: Any
) -> PanelUserWithPassword:
    tenant = await _active_tenant(session, tenant_id)
    password = generate_temporary_password()
    async with _instance(session, tenant, stack) as (instance, token):
        user = await stack.medusa.set_temporary_password(
            instance, str(user_id), password, internal_token=token
        )
    return _with_password(user, password)
