from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_session, get_stack
from admin_api.schemas.tenant_users import PanelUserList
from admin_api.services.tenants.users import list_tenant_users

router = APIRouter(prefix="/admin/tenants/{tenant_id}/users", tags=["TenantUsers"])
Session = Annotated[AsyncSession, Depends(get_session)]
Stack = Annotated[Any, Depends(get_stack)]


@router.get("", response_model=PanelUserList, summary="Listar los usuarios del comercio")
async def list_tenant_users_endpoint(
    tenant_id: uuid.UUID, session: Session, stack: Stack
) -> PanelUserList:
    return await list_tenant_users(session, tenant_id=tenant_id, stack=stack)
