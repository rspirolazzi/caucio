from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_operator, get_session, get_stack
from admin_api.core.errors import (
    AppError,
    ConflictError,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
)
from admin_api.core.security import OperatorPrincipal
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.order_states import (
    CatalogVersionList,
    CatalogVersionRequest,
    OrderStateCatalog,
)
from admin_api.services.ingestion.order_states import (
    create_order_state_catalog,
    get_order_state_catalog,
    list_order_state_versions,
)
from admin_api.services.provisioning.queries import get_tenant_or_404

router = APIRouter(prefix="/admin", tags=["OrderStates"])
Stack = Annotated[Any, Depends(get_stack)]
Session = Annotated[AsyncSession, Depends(get_session)]
Operator = Annotated[OperatorPrincipal, Depends(get_operator)]


def _raise_integration_error(exc: IntegrationError) -> None:
    if exc.code == "STATE_NOT_FOUND":
        raise NotFoundError(code=ErrorCode.STATE_NOT_FOUND, detail=str(exc)) from exc
    if exc.code in {"STATE_KEY_CONFLICT", "STATE_CATALOG_VERSION_CONFLICT"}:
        raise ConflictError(code=exc.code, detail=str(exc)) from exc
    if exc.code in {
        "INVALID_STATE_CATALOG",
        "STATE_REPLACEMENT_NOT_ALLOWED",
        "INVALID_STATE_TRANSITION",
    }:
        raise AppError(status_code=422, code=exc.code, detail=str(exc)) from exc
    if exc.code == "FORBIDDEN":
        raise ForbiddenError(detail=str(exc)) from exc
    if exc.code.startswith("MEDUSA_") or exc.transient:
        raise AppError(
            status_code=503,
            code=ErrorCode.SERVICE_UNAVAILABLE,
            detail="The tenant order state service is unavailable",
        ) from exc
    raise AppError(
        status_code=503,
        code=ErrorCode.SERVICE_UNAVAILABLE,
        detail="The tenant order state service rejected the request",
    ) from exc


@router.get(
    "/tenants/{tenant_id}/order-states",
    response_model=OrderStateCatalog,
    summary="Consultar el catálogo de estados del pedido de un tenant",
)
async def get_order_state_catalog_endpoint(
    tenant_id: uuid.UUID,
    _operator: Operator,
    session: Session,
    stack: Stack,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> OrderStateCatalog:
    await get_tenant_or_404(session, tenant_id)
    try:
        data = await get_order_state_catalog(
            session, tenant_id=tenant_id, version=version, stack=stack
        )
    except IntegrationError as exc:
        _raise_integration_error(exc)
        raise
    data["tenant_id"] = str(tenant_id)
    return OrderStateCatalog.model_validate(data)


@router.get(
    "/tenants/{tenant_id}/order-states/versions",
    response_model=CatalogVersionList,
    summary="Listar las versiones del catálogo de estados",
)
async def list_order_state_catalog_versions_endpoint(
    tenant_id: uuid.UUID,
    _operator: Operator,
    session: Session,
    stack: Stack,
) -> CatalogVersionList:
    await get_tenant_or_404(session, tenant_id)
    try:
        data = await list_order_state_versions(
            session, tenant_id=tenant_id, stack=stack
        )
    except IntegrationError as exc:
        _raise_integration_error(exc)
        raise
    return CatalogVersionList.model_validate(data)


@router.post(
    "/tenants/{tenant_id}/order-states",
    response_model=OrderStateCatalog,
    status_code=201,
    summary="Crear una nueva versión del catálogo de estados",
)
async def create_order_state_catalog_version_endpoint(
    tenant_id: uuid.UUID,
    payload: CatalogVersionRequest,
    _operator: Operator,
    session: Session,
    stack: Stack,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", max_length=128)
    ] = None,
) -> OrderStateCatalog:
    await get_tenant_or_404(session, tenant_id)
    try:
        data = await create_order_state_catalog(
            session,
            tenant_id=tenant_id,
            payload={
                "client_request_id": idempotency_key
                or f"admin-{uuid.uuid4().hex}",
                "base_version": payload.base_version,
                "states": [state.model_dump(mode="json") for state in payload.states],
                "notes": payload.notes,
            },
            stack=stack,
        )
    except IntegrationError as exc:
        _raise_integration_error(exc)
        raise
    data["tenant_id"] = str(tenant_id)
    return OrderStateCatalog.model_validate(data)
