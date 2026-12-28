from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_activity, get_operator, get_session, get_stack
from admin_api.core.errors import ServiceUnavailableError
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.activity import ActivityReference
from admin_api.domain.provisioning import AttemptStatus, ProvisioningAttempt
from admin_api.domain.tenant import TenantStatus
from admin_api.schemas.tenants import (
    CountryCode,
    HealthCheckList,
    Plan,
    PlanList,
    ProvisioningAttemptDetail,
    ProvisioningAttemptList,
    ProvisioningAttemptSummary,
    TenantCreateRequest,
    TenantDetail,
    TenantName,
    TenantPage,
    TenantRenameRequest,
    TenantSummary,
)
from admin_api.services.activity import ActivityEntry
from admin_api.services.licensing.plans import list_plans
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
from admin_api.services.tenants.health import check_tenant_health
from admin_api.services.tenants.listing import list_tenants
from admin_api.services.tenants.profile import rename_tenant
from admin_api.workers.provisioning_tasks import (
    enqueue_cleanup_task,
    enqueue_provisioning_task,
)

router = APIRouter(prefix="/admin", tags=["Tenants", "Provisioning"])

Activity = Annotated[ActivityEntry, Depends(get_activity)]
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


@router.get(
    "/plans", response_model=PlanList, summary="Listar los planes activos y su límite"
)
async def list_plans_endpoint(stack: Annotated[Any, Depends(get_stack)]) -> PlanList:
    return PlanList(
        items=[Plan(code=plan.code, max_sources=plan.max_sources) for plan in await list_plans(stack)]
    )


@router.get("/tenants", response_model=TenantPage, summary="Listar comercios")
async def list_tenants_endpoint(
    session: Annotated[AsyncSession, Depends(get_session)],
    search: Annotated[str | None, Query(max_length=255)] = None,
    country_code: CountryCode | None = None,
    plan_code: Annotated[str | None, Query(max_length=64)] = None,
    status: TenantStatus | None = None,
    # Up to what the database accepts as an offset.
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> TenantPage:
    return await list_tenants(
        session,
        search=search,
        country_code=country_code,
        plan_code=plan_code,
        status=status,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/tenants",
    response_model=TenantSummary,
    status_code=201,
    summary="Iniciar el alta de un tenant",
)
async def create_tenant_endpoint(
    payload: TenantCreateRequest,
    response: Response,
    activity: Activity,
    idempotency_key: IdempotencyKey,
    operator: Annotated[OperatorPrincipal, Depends(get_operator)],
    session: Annotated[AsyncSession, Depends(get_session)],
    stack: Annotated[Any, Depends(get_stack)],
) -> TenantSummary:
    result = await create_tenant(
        session, payload, str(idempotency_key), operator, stack
    )
    activity.tenant_id = result.tenant.id
    activity.refer_to(ActivityReference.PROVISIONING_ATTEMPT, result.attempt.id)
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
    operator: Annotated[OperatorPrincipal, Depends(get_operator)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TenantDetail:
    return await load_tenant_detail(session, tenant_id)


@router.patch(
    "/tenants/{tenant_id}", response_model=TenantName, summary="Cambiar el nombre visible"
)
async def rename_tenant_endpoint(
    tenant_id: uuid.UUID,
    payload: TenantRenameRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    stack: Annotated[Any, Depends(get_stack)],
) -> TenantName:
    return await rename_tenant(
        session,
        tenant_id=tenant_id,
        name=payload.name,
        expected_name=payload.expected_name,
        stack=stack,
    )


@router.post(
    "/tenants/{tenant_id}/health-checks",
    response_model=HealthCheckList,
    summary="Comprobar la salud ahora",
)
async def check_tenant_health_endpoint(
    tenant_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    stack: Annotated[Any, Depends(get_stack)],
) -> HealthCheckList:
    return await check_tenant_health(session, tenant_id=tenant_id, stack=stack)


@router.get(
    "/tenants/{tenant_id}/provisioning-attempts",
    response_model=ProvisioningAttemptList,
    summary="Listar los intentos de provisioning del tenant",
)
async def list_attempts_endpoint(
    tenant_id: uuid.UUID,
    operator: Annotated[OperatorPrincipal, Depends(get_operator)],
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
    operator: Annotated[OperatorPrincipal, Depends(get_operator)],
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
    activity: Activity,
    idempotency_key: IdempotencyKey,
    operator: Annotated[OperatorPrincipal, Depends(get_operator)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProvisioningAttemptSummary:
    await get_tenant_or_404(session, tenant_id)
    result = await create_retry_attempt(
        session, tenant_id, str(idempotency_key), operator
    )
    activity.refer_to(ActivityReference.PROVISIONING_ATTEMPT, result.attempt.id)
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
async def retry_provisioning_cleanup_endpoint(
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
    activity: Activity,
    operator: Annotated[OperatorPrincipal, Depends(get_operator)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProvisioningAttemptDetail:
    attempt = await request_cleanup_retry(session, tenant_id, attempt_id)
    activity.refer_to(ActivityReference.PROVISIONING_ATTEMPT, attempt.id)
    try:
        enqueue_cleanup_task(attempt.id)
    except Exception as exc:  # noqa: BLE001
        raise ServiceUnavailableError(
            "The cleanup queue is unavailable; retry the cleanup request"
        ) from exc
    return await load_attempt_detail(session, tenant_id, attempt_id)
