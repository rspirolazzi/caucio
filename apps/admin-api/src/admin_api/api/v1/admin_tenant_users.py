from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_activity, get_session, get_stack
from admin_api.domain.activity import ActivityTarget
from admin_api.schemas.tenant_users import (
    PanelUser,
    PanelUserCreateRequest,
    PanelUserList,
    PanelUserRoleRequest,
    PanelUserWithPassword,
)
from admin_api.services.activity import ActivityEntry
from admin_api.services.tenants import users

router = APIRouter(prefix="/admin/tenants/{tenant_id}/users", tags=["TenantUsers"])
Session = Annotated[AsyncSession, Depends(get_session)]
Stack = Annotated[Any, Depends(get_stack)]
Activity = Annotated[ActivityEntry, Depends(get_activity)]


@router.get("", response_model=PanelUserList, summary="Listar los usuarios del comercio")
async def list_tenant_users_endpoint(
    tenant_id: uuid.UUID, session: Session, stack: Stack
) -> PanelUserList:
    return await users.list_tenant_users(session, tenant_id=tenant_id, stack=stack)


@router.post(
    "",
    response_model=PanelUserWithPassword,
    status_code=201,
    summary="Crear un usuario del comercio",
)
async def create_tenant_user_endpoint(
    tenant_id: uuid.UUID,
    payload: PanelUserCreateRequest,
    activity: Activity,
    session: Session,
    stack: Stack,
) -> PanelUserWithPassword:
    created = await users.create_tenant_user(
        session, tenant_id=tenant_id, email=payload.email, role=payload.role, stack=stack
    )
    activity.aim_at(ActivityTarget.PANEL_USER, str(created.user.id))
    return created


@router.patch("/{user_id}", response_model=PanelUser, summary="Cambiar el rol")
async def change_tenant_user_role_endpoint(
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: PanelUserRoleRequest,
    session: Session,
    stack: Stack,
) -> PanelUser:
    return await users.change_tenant_user_role(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        role=payload.role,
        expected_role=payload.expected_role,
        stack=stack,
    )


@router.delete("/{user_id}", status_code=204, summary="Revocar un usuario")
async def revoke_tenant_user_endpoint(
    tenant_id: uuid.UUID, user_id: uuid.UUID, session: Session, stack: Stack
) -> None:
    await users.revoke_tenant_user(session, tenant_id=tenant_id, user_id=user_id, stack=stack)


@router.post(
    "/{user_id}/temporary-password",
    response_model=PanelUserWithPassword,
    summary="Generar una contraseña temporal nueva",
)
async def reset_tenant_user_password_endpoint(
    tenant_id: uuid.UUID, user_id: uuid.UUID, session: Session, stack: Stack
) -> PanelUserWithPassword:
    return await users.reset_tenant_user_password(
        session, tenant_id=tenant_id, user_id=user_id, stack=stack
    )
