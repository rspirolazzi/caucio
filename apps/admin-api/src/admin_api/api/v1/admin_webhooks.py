from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_operator, get_session, get_stack
from admin_api.core.config import Settings, get_settings
from admin_api.core.errors import (
    AppError,
    ConflictError,
    ErrorCode,
    NotFoundError,
)
from admin_api.core.logging import get_logger
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import ChannelSourceConfig
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.ingestion import (
    ChannelSourceConfigRequest,
    ChannelSourceConfigView,
    HmacVerifier,
    IngestionAlertList,
    RetryPolicy,
    WebhookDeliveryList,
    WebhookMetricsResponse,
)
from admin_api.services.ingestion.delivery_queries import (
    ingestion_alerts,
    webhook_deliveries,
    webhook_metrics,
)
from admin_api.services.ingestion.source_config import (
    configure_channel_source,
    disable_channel_source,
    enable_channel_source,
    get_source_config,
)
from admin_api.services.provisioning.queries import get_tenant_or_404
from admin_api.workers.ingestion_tasks import enqueue_sync_ingress_routes

logger = get_logger(__name__)
router = APIRouter(prefix="/admin", tags=["Ingestion"])
Stack = Annotated[Any, Depends(get_stack)]
Session = Annotated[AsyncSession, Depends(get_session)]
Operator = Annotated[OperatorPrincipal, Depends(get_operator)]


def _view(config: ChannelSourceConfig) -> ChannelSourceConfigView:
    verifier_data = dict(config.verifier_profile or {})
    verifier = (
        HmacVerifier(
            header=str(verifier_data.get("header", "")),
            hash=str(verifier_data.get("hash", "")),
            encoding=str(verifier_data.get("encoding", "")),
        )
        if verifier_data
        else None
    )
    retry = RetryPolicy(**config.retry_policy) if config.retry_policy else None
    return ChannelSourceConfigView(
        tenant_id=str(config.tenant_id),
        channel=config.channel,
        status=config.status,
        webhook_url=config.public_url,
        hmac_secret_configured=bool(config.hmac_secret_ref),
        verifier=verifier,
        idempotency_key_locations=list(config.idempotency_key_locations or []),
        retry_policy=retry,
        source_id=config.source_id,
        endpoint_id=config.endpoint_id,
        n8n_workflow_id=config.n8n_workflow_id,
        configured_at=config.configured_at,
        created_at=config.created_at,
        updated_at=config.updated_at,
    )


def _raise_integration_error(exc: IntegrationError) -> None:
    mapping = {
        "SOURCE_CONFIG_NOT_FOUND": (404, ErrorCode.SOURCE_CONFIG_NOT_FOUND),
        "CHANNEL_NOT_SELECTED": (404, ErrorCode.CHANNEL_NOT_SELECTED),
        "CHANNEL_HMAC_NOT_CONFIGURED": (409, ErrorCode.CHANNEL_HMAC_NOT_CONFIGURED),
        "SOURCE_CONFIG_CONFLICT": (409, ErrorCode.SOURCE_CONFIG_CONFLICT),
        "CONVOY_UNAVAILABLE": (503, ErrorCode.CONVOY_UNAVAILABLE),
        "TRAEFIK_ROUTE_FAILED": (503, ErrorCode.TRAEFIK_ROUTE_FAILED),
    }
    if exc.code in mapping:
        status, code = mapping[exc.code]
        if status == 404:
            raise NotFoundError(code=code, detail=str(exc)) from exc
        if status == 409:
            raise ConflictError(code=code, detail=str(exc)) from exc
        raise AppError(status_code=503, code=code, detail=str(exc)) from exc
    if exc.code.startswith(("CONVOY_", "TRAEFIK_", "N8N_", "MEDUSA_")) or exc.transient:
        raise AppError(
            status_code=503,
            code=ErrorCode.SERVICE_UNAVAILABLE,
            detail="An ingestion dependency is unavailable",
        ) from exc
    raise AppError(
        status_code=409,
        code=ErrorCode.SOURCE_CONFIG_CONFLICT,
        detail=str(exc),
    ) from exc


@router.get(
    "/tenants/{tenant_id}/channels/{channel}/source-config",
    response_model=ChannelSourceConfigView,
    summary="Consultar la configuración de ingesta de un canal",
)
async def get_channel_source_config_endpoint(
    tenant_id: uuid.UUID,
    channel: Channel,
    operator: Operator,
    session: Session,
) -> ChannelSourceConfigView:
    await get_tenant_or_404(session, tenant_id)
    config = await get_source_config(session, tenant_id, channel)
    if config is None:
        raise NotFoundError(
            code=ErrorCode.SOURCE_CONFIG_NOT_FOUND,
            detail="Channel source configuration not found",
        )
    return _view(config)


@router.put(
    "/tenants/{tenant_id}/channels/{channel}/source-config",
    response_model=ChannelSourceConfigView,
    summary="Configurar o rotar el secreto HMAC de un canal",
)
async def configure_channel_source_endpoint(
    tenant_id: uuid.UUID,
    channel: Channel,
    payload: ChannelSourceConfigRequest,
    operator: Operator,
    session: Session,
    stack: Stack,
    settings: Annotated[Settings, Depends(get_settings)],
) -> ChannelSourceConfigView:
    tenant = await get_tenant_or_404(session, tenant_id)
    try:
        config = await configure_channel_source(
            session,
            tenant=tenant,
            channel=channel,
            hmac_secret=payload.hmac_secret,
            check_configured_at="expected_configured_at" in payload.model_fields_set,
            expected_configured_at=payload.expected_configured_at,
            stack=stack,
            settings=settings,
        )
    except IntegrationError as exc:
        _raise_integration_error(exc)
        raise
    enqueue_sync_ingress_routes(tenant.id)
    logger.info(
        "channel_source_configured",
        tenant_id=str(tenant.id),
        channel=channel.value,
    )
    return _view(config)


@router.post(
    "/tenants/{tenant_id}/channels/{channel}/source-config/disable",
    response_model=ChannelSourceConfigView,
    summary="Deshabilitar la ingesta de un canal",
)
async def disable_channel_source_endpoint(
    tenant_id: uuid.UUID,
    channel: Channel,
    operator: Operator,
    session: Session,
    stack: Stack,
) -> ChannelSourceConfigView:
    tenant = await get_tenant_or_404(session, tenant_id)
    try:
        config = await disable_channel_source(
            session, tenant=tenant, channel=channel, stack=stack
        )
    except IntegrationError as exc:
        _raise_integration_error(exc)
        raise
    enqueue_sync_ingress_routes(tenant.id)
    logger.info(
        "channel_source_disabled",
        tenant_id=str(tenant.id),
        channel=channel.value,
    )
    return _view(config)


@router.post(
    "/tenants/{tenant_id}/channels/{channel}/source-config/enable",
    response_model=ChannelSourceConfigView,
    summary="Habilitar la ingesta de un canal",
)
async def enable_channel_source_endpoint(
    tenant_id: uuid.UUID,
    channel: Channel,
    operator: Operator,
    session: Session,
    stack: Stack,
) -> ChannelSourceConfigView:
    tenant = await get_tenant_or_404(session, tenant_id)
    try:
        config = await enable_channel_source(
            session, tenant=tenant, channel=channel, stack=stack
        )
    except IntegrationError as exc:
        _raise_integration_error(exc)
        raise
    enqueue_sync_ingress_routes(tenant.id)
    logger.info(
        "channel_source_enabled",
        tenant_id=str(tenant.id),
        channel=channel.value,
    )
    return _view(config)


@router.get(
    "/tenants/{tenant_id}/webhook-metrics",
    response_model=WebhookMetricsResponse,
    summary="Consultar métricas de ingesta por canal",
)
async def get_webhook_metrics_endpoint(
    tenant_id: uuid.UUID,
    operator: Operator,
    session: Session,
    stack: Stack,
    channel: Channel | None = None,
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = None,
) -> WebhookMetricsResponse:
    await get_tenant_or_404(session, tenant_id)
    try:
        return await webhook_metrics(
            session,
            tenant_id=tenant_id,
            channel=channel,
            start=from_,
            end=to,
            stack=stack,
        )
    except IntegrationError as exc:
        _raise_integration_error(exc)
        raise


@router.get(
    "/tenants/{tenant_id}/webhook-deliveries",
    response_model=WebhookDeliveryList,
    summary="Listar entregas de webhook del tenant",
)
async def list_webhook_deliveries_endpoint(
    tenant_id: uuid.UUID,
    operator: Operator,
    session: Session,
    stack: Stack,
    channel: Channel | None = None,
    status: Literal["received", "delivered", "failed", "discarded"] | None = None,
    event_id: str | None = None,
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = None,
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> WebhookDeliveryList:
    await get_tenant_or_404(session, tenant_id)
    try:
        return await webhook_deliveries(
            session,
            tenant_id=tenant_id,
            channel=channel,
            status=status,
            event_id=event_id,
            start=from_,
            end=to,
            limit=limit,
            cursor=cursor,
            stack=stack,
        )
    except IntegrationError as exc:
        _raise_integration_error(exc)
        raise


@router.get(
    "/tenants/{tenant_id}/ingestion-alerts",
    response_model=IngestionAlertList,
    summary="Listar alertas de mapeo faltante del tenant",
)
async def list_ingestion_alerts_endpoint(
    tenant_id: uuid.UUID,
    operator: Operator,
    session: Session,
    stack: Stack,
    channel: Channel | None = None,
    resolved: bool | None = None,
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> IngestionAlertList:
    await get_tenant_or_404(session, tenant_id)
    try:
        return await ingestion_alerts(
            session,
            tenant_id=tenant_id,
            channel=channel,
            resolved=resolved,
            limit=limit,
            cursor=cursor,
            stack=stack,
        )
    except IntegrationError as exc:
        _raise_integration_error(exc)
        raise
