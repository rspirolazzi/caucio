from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_activity, get_session
from admin_api.domain.activity import ActivityTarget
from admin_api.schemas.operators import (
    OperatorCreateRequest,
    OperatorList,
    OperatorUpdateRequest,
    OperatorView,
    OperatorWithPassword,
)
from admin_api.services.activity import ActivityEntry
from admin_api.services.operators import accounts

router = APIRouter(prefix="/admin/operators", tags=["Operators"])
Session = Annotated[AsyncSession, Depends(get_session)]
Activity = Annotated[ActivityEntry, Depends(get_activity)]


@router.get("", response_model=OperatorList, summary="Listar operadores")
async def list_operators_endpoint(session: Session) -> OperatorList:
    operators = await accounts.list_operators(session)
    return OperatorList(items=[OperatorView.of(operator) for operator in operators])


@router.post(
    "", response_model=OperatorWithPassword, status_code=201, summary="Crear un operador"
)
async def create_operator_endpoint(
    payload: OperatorCreateRequest, activity: Activity, session: Session
) -> OperatorWithPassword:
    operator, password = await accounts.create_operator(session, payload.email, payload.role)
    await session.commit()
    activity.aim_at(ActivityTarget.OPERATOR, str(operator.id))
    return OperatorWithPassword.of(operator, password)


@router.patch(
    "/{operator_id}", response_model=OperatorView, summary="Cambiar el rol o el estado"
)
async def update_operator_endpoint(
    operator_id: uuid.UUID, payload: OperatorUpdateRequest, session: Session
) -> OperatorView:
    operator = await accounts.update_operator(
        session,
        operator_id,
        role=payload.role,
        status=payload.status,
        expected_role=payload.expected_role,
        expected_status=payload.expected_status,
    )
    await session.commit()
    return OperatorView.of(operator)


@router.post(
    "/{operator_id}/reset-access",
    response_model=OperatorWithPassword,
    summary="Restablecer contraseña y segundo factor",
)
async def reset_operator_access_endpoint(
    operator_id: uuid.UUID, session: Session
) -> OperatorWithPassword:
    operator, password = await accounts.reset_operator_access(session, operator_id)
    await session.commit()
    return OperatorWithPassword.of(operator, password)
