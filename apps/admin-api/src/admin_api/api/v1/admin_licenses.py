from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_activity, get_operator, get_session, get_stack
from admin_api.core.errors import ServiceUnavailableError
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.activity import ActivityReference
from admin_api.domain.licensing import LicenseOperation, LicenseOperationStatus
from admin_api.schemas.licensing import (
    LicenseAuditPage,
    LicenseOperationView,
    PlanChangeRequest,
    ReactivateRequest,
    SuspendRequest,
    TenantLicenseView,
)
from admin_api.services.activity import ActivityEntry
from admin_api.services.licensing.operations import (
    get_operation,
    request_reactivation,
    request_suspension,
    retry_operation,
)
from admin_api.services.licensing.plan_change import change_tenant_plan
from admin_api.services.licensing.queries import load_license, load_license_audit
from admin_api.workers.license_tasks import enqueue_license_operation

router = APIRouter(prefix="/admin/tenants/{tenant_id}", tags=["Licenses"])
Stack = Annotated[Any, Depends(get_stack)]
Session = Annotated[AsyncSession, Depends(get_session)]
Activity = Annotated[ActivityEntry, Depends(get_activity)]
Operator = Annotated[OperatorPrincipal, Depends(get_operator)]


def _accepted(
    operation: LicenseOperation, response: Response, activity: ActivityEntry
) -> LicenseOperationView:
    activity.refer_to(ActivityReference.LICENSE_OPERATION, operation.id)
    # Also when the request is repeated: the first message may not have reached the queue, and
    # a second one does nothing. A periodic task sends the lost ones too.
    if operation.status == LicenseOperationStatus.QUEUED:
        try:
            enqueue_license_operation(operation.id)
        except Exception as exc:  # noqa: BLE001
            raise ServiceUnavailableError(
                "The operation was accepted and will start once the queue is available"
            ) from exc
    response.status_code = 202
    response.headers["Location"] = (
        f"/admin/tenants/{operation.tenant_id}/license-operations/{operation.id}"
    )
    return LicenseOperationView.model_validate(operation)


@router.get(
    "/license",
    response_model=TenantLicenseView,
    summary="Consultar plan, uso del límite, licencia y operación en curso",
)
async def get_license_endpoint(
    tenant_id: uuid.UUID, operator: Operator, session: Session, stack: Stack
) -> TenantLicenseView:
    return await load_license(session, tenant_id=tenant_id, stack=stack)


@router.post(
    "/suspend",
    response_model=TenantLicenseView | LicenseOperationView,
    responses={
        200: {"model": TenantLicenseView, "description": "El tenant ya estaba suspendido."},
        202: {"model": LicenseOperationView, "description": "Operación en curso."},
    },
    summary="Suspender un tenant",
)
async def suspend_tenant_endpoint(
    tenant_id: uuid.UUID,
    payload: SuspendRequest,
    response: Response,
    activity: Activity,
    operator: Operator,
    session: Session,
    stack: Stack,
) -> TenantLicenseView | LicenseOperationView:
    operation = await request_suspension(
        session, tenant_id=tenant_id, reason=payload.reason, actor=operator.subject
    )
    if operation is None:
        return await load_license(session, tenant_id=tenant_id, stack=stack)
    return _accepted(operation, response, activity)


@router.post(
    "/reactivate",
    response_model=TenantLicenseView | LicenseOperationView,
    responses={
        200: {"model": TenantLicenseView, "description": "El tenant ya estaba activo."},
        202: {"model": LicenseOperationView, "description": "Operación en curso."},
    },
    summary="Reactivar un tenant suspendido",
)
async def reactivate_tenant_endpoint(
    tenant_id: uuid.UUID,
    response: Response,
    activity: Activity,
    operator: Operator,
    session: Session,
    stack: Stack,
    payload: ReactivateRequest | None = None,
) -> TenantLicenseView | LicenseOperationView:
    operation = await request_reactivation(
        session,
        tenant_id=tenant_id,
        reason=payload.reason if payload else None,
        actor=operator.subject,
        stack=stack,
    )
    if operation is None:
        return await load_license(session, tenant_id=tenant_id, stack=stack)
    return _accepted(operation, response, activity)


@router.put(
    "/plan",
    response_model=TenantLicenseView,
    summary="Cambiar el plan de un tenant",
)
async def change_tenant_plan_endpoint(
    tenant_id: uuid.UUID,
    payload: PlanChangeRequest,
    operator: Operator,
    session: Session,
    stack: Stack,
) -> TenantLicenseView:
    await change_tenant_plan(
        session,
        tenant_id=tenant_id,
        plan_code=payload.plan_code,
        expected_plan_code=payload.expected_plan_code,
        actor=operator.subject,
        stack=stack,
    )
    return await load_license(session, tenant_id=tenant_id, stack=stack)


@router.get(
    "/license-operations/{operation_id}",
    response_model=LicenseOperationView,
    summary="Consultar los pasos de una operación",
)
async def get_license_operation_endpoint(
    tenant_id: uuid.UUID, operation_id: uuid.UUID, operator: Operator, session: Session
) -> LicenseOperationView:
    return LicenseOperationView.model_validate(
        await get_operation(session, tenant_id=tenant_id, operation_id=operation_id)
    )


@router.post(
    "/license-operations/{operation_id}/retry",
    response_model=LicenseOperationView,
    status_code=202,
    summary="Reintentar los pasos pendientes de una operación incompleta",
)
async def retry_license_operation_endpoint(
    tenant_id: uuid.UUID,
    operation_id: uuid.UUID,
    response: Response,
    activity: Activity,
    operator: Operator,
    session: Session,
) -> LicenseOperationView:
    operation = await retry_operation(
        session, tenant_id=tenant_id, operation_id=operation_id, actor=operator.subject
    )
    return _accepted(operation, response, activity)


@router.get(
    "/license-audit",
    response_model=LicenseAuditPage,
    summary="Listar el historial de licencia, del más nuevo al más viejo",
)
async def list_license_audit_endpoint(
    tenant_id: uuid.UUID,
    operator: Operator,
    session: Session,
    cursor: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> LicenseAuditPage:
    return await load_license_audit(session, tenant_id=tenant_id, cursor=cursor, limit=limit)
