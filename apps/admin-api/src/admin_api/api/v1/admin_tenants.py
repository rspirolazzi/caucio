from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_session, require_platform_admin
from admin_api.core.errors import ServiceUnavailableError
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.provisioning import AttemptStatus, ProvisioningAttempt
from admin_api.schemas.tenants import (
    ProvisioningAttemptDetail,
    ProvisioningAttemptList,
    ProvisioningAttemptSummary,
    TenantCreateRequest,
    TenantDetail,
    TenantSummary,
)
from admin_api.services.provisioning.intake import (
    create_retry_attempt,
    create_tenant,
    request_cleanup_retry,
)
from admin_api.services.provisioning.queries import (
    get_tenant_or_404,
    list_attempts,
    load_attempt_detail,
    load_attempt_summary,
    load_tenant_detail,
    load_tenant_summary,
)
from admin_api.workers.provisioning_tasks import (
    enqueue_cleanup_task,
    enqueue_provisioning_task,
)

router = APIRouter(prefix="/admin", tags=["Tenants", "Provisioning"])

IdempotencyKey = Annotated[
    uuid.UUID,
    Header(
        alias="Idempotency-Key",
        description="Client-generated UUID used to make tenant creation and retry idempotent.",
    ),
]


def _enqueue_provisioning(attempt: ProvisioningAttempt, *, replayed: bool) -> None:
    if replayed and attempt.status != AttemptStatus.QUEUED:
        return
    try:
        enqueue_provisioning_task(attempt.id)
    except Exception as exc:  # noqa: BLE001
        raise ServiceUnavailableError(
            "The provisioning queue is unavailable; retry with the same idempotency key"
        ) from exc


@router.post(
    "/tenants",
    response_model=TenantSummary,
    status_code=201,
    summary="Iniciar el alta de un tenant",
)
async def create_tenant_endpoint(
    payload: TenantCreateRequest,
    response: Response,
    idempotency_key: IdempotencyKey,
    operator: Annotated[OperatorPrincipal, Depends(require_platform_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TenantSummary:
    result = await create_tenant(
        session, payload, str(idempotency_key), operator
    )
    _enqueue_provisioning(result.attempt, replayed=result.replayed)
    summary = await load_tenant_summary(session, result.tenant.id)
    response.headers["Location"] = f"/admin/tenants/{result.tenant.id}"
    response.headers["Idempotent-Replayed"] = "true" if result.replayed else "false"
    return summary


@router.get(
    "/tenants/{tenant_id}",
    response_model=TenantDetail,
    summary="Consultar un tenant y el estado de su provisioning",
)
async def get_tenant_endpoint(
    tenant_id: uuid.UUID,
    operator: Annotated[OperatorPrincipal, Depends(require_platform_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TenantDetail:
    return await load_tenant_detail(session, tenant_id)


@router.get(
    "/tenants/{tenant_id}/provisioning-attempts",
    response_model=ProvisioningAttemptList,
    summary="Listar los intentos de provisioning del tenant",
)
async def list_attempts_endpoint(
    tenant_id: uuid.UUID,
    operator: Annotated[OperatorPrincipal, Depends(require_platform_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProvisioningAttemptList:
    return await list_attempts(session, tenant_id)


@router.get(
    "/tenants/{tenant_id}/provisioning-attempts/{attempt_id}",
    response_model=ProvisioningAttemptDetail,
    summary="Consultar el detalle de un intento",
)
async def get_attempt_endpoint(
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
    operator: Annotated[OperatorPrincipal, Depends(require_platform_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProvisioningAttemptDetail:
    return await load_attempt_detail(session, tenant_id, attempt_id)


@router.post(
    "/tenants/{tenant_id}/provisioning-attempts",
    response_model=ProvisioningAttemptSummary,
    status_code=201,
    summary="Crear un intento nuevo para un tenant con provisioning fallido",
)
async def retry_provisioning_endpoint(
    tenant_id: uuid.UUID,
    response: Response,
    idempotency_key: IdempotencyKey,
    operator: Annotated[OperatorPrincipal, Depends(require_platform_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProvisioningAttemptSummary:
    await get_tenant_or_404(session, tenant_id)
    result = await create_retry_attempt(
        session, tenant_id, str(idempotency_key), operator
    )
    _enqueue_provisioning(result.attempt, replayed=result.replayed)
    summary = await load_attempt_summary(session, tenant_id, result.attempt.id)
    response.headers["Location"] = (
        f"/admin/tenants/{tenant_id}/provisioning-attempts/{result.attempt.id}"
    )
    return summary


@router.post(
    "/tenants/{tenant_id}/provisioning-attempts/{attempt_id}/cleanup-retries",
    response_model=ProvisioningAttemptDetail,
    status_code=202,
    summary="Reintentar la limpieza de un intento fallido",
)
async def retry_attempt_cleanup_endpoint(
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
    operator: Annotated[OperatorPrincipal, Depends(require_platform_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProvisioningAttemptDetail:
    attempt = await request_cleanup_retry(session, tenant_id, attempt_id)
    try:
        enqueue_cleanup_task(attempt.id)
    except Exception as exc:  # noqa: BLE001
        raise ServiceUnavailableError(
            "The cleanup queue is unavailable; retry the cleanup request"
        ) from exc
    return await load_attempt_detail(session, tenant_id, attempt_id)
