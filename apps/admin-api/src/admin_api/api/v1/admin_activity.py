from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_session
from admin_api.schemas.activity import ActivityPage
from admin_api.services.activity import list_activity

router = APIRouter(prefix="/admin/activity", tags=["Activity"])


@router.get(
    "",
    response_model=ActivityPage,
    summary="Consultar la actividad, de la más nueva a la más vieja",
)
async def list_activity_endpoint(
    session: Annotated[AsyncSession, Depends(get_session)],
    tenant_id: uuid.UUID | None = None,
    actor: Annotated[str | None, Query(max_length=255)] = None,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: Annotated[datetime | None, Query(description="Sin incluir ese instante.")] = None,
    cursor: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ActivityPage:
    return await list_activity(
        session,
        tenant_id=tenant_id,
        actor=actor,
        start=from_,
        end=to,
        cursor=cursor,
        limit=limit,
    )
