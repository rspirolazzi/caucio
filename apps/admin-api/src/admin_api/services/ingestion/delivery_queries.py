from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import AppError, ErrorCode
from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import ChannelSourceConfig
from admin_api.domain.provisioning import (
    ProvisioningAttempt,
    ResourceStatus,
    ResourceType,
    SecretReference,
    TenantResource,
)
from admin_api.integrations.convoy_read import (
    ALWAYS,
    CONVOY_STATUSES,
    convoy_period,
    deliveries_for_channel,
    metrics_for_channel,
)
from admin_api.integrations.protocols import ExternalRef, IntegrationError
from admin_api.schemas.ingestion import (
    IngestionAlert,
    IngestionAlertList,
    WebhookDelivery,
    WebhookDeliveryList,
    WebhookMetric,
    WebhookMetricsResponse,
)
from admin_api.services.licensing.resources import source_configs


async def _source_configs(
    session: AsyncSession, tenant_id: uuid.UUID, channel: Channel | None
) -> list[ChannelSourceConfig]:
    return [
        config
        for config in await source_configs(session, tenant_id)
        if channel is None or config.channel == channel
    ]


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _period(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    if start > end:
        # Otherwise it would answer that there was nothing.
        raise AppError(
            status_code=422,
            code=ErrorCode.VALIDATION_ERROR,
            detail="The period starts after its end",
        )
    return start, end


async def webhook_metrics(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    channel: Channel | None,
    start: datetime | None,
    end: datetime | None,
    stack: Any,
) -> WebhookMetricsResponse:
    end = _utc(end or datetime.now(UTC))
    start, end = _period(_utc(start) if start else end - timedelta(days=1), end)
    params = convoy_period(start, end)
    items: list[WebhookMetric] = []
    for config in await _source_configs(session, tenant_id, channel):
        events = await stack.convoy.list_events(
            config.convoy_project_id, source_id=config.source_id, params=params
        )
        deliveries = await stack.convoy.list_event_deliveries(
            config.convoy_project_id, endpoint_id=config.endpoint_id, params=params
        )
        items.append(
            metrics_for_channel(
                config.channel,
                source_id=config.source_id,
                events=events,
                deliveries=deliveries,
                start=start,
                end=end,
            )
        )
    return WebhookMetricsResponse.model_validate(
        {
            "tenant_id": str(tenant_id),
            "from": start,
            "to": end,
            "items": items,
        }
    )


async def webhook_deliveries(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    channel: Channel | None,
    status: str | None,
    event_id: str | None,
    start: datetime | None,
    end: datetime | None,
    limit: int,
    cursor: str | None = None,
    stack: Any,
) -> WebhookDeliveryList:
    """The newest first, of every channel."""
    offset = 0
    if cursor:
        try:
            offset = max(0, int(cursor))
        except ValueError:
            offset = 0
    start, end = _period(_utc(start or ALWAYS), _utc(end or datetime.now(UTC)))
    # Convoy filters too, so that what is looked for is in the pages that are read.
    params: dict[str, Any] = convoy_period(start, end)
    if status:
        params["status"] = list(CONVOY_STATUSES[status])
    if event_id:
        params["eventId"] = event_id
    items: list[WebhookDelivery] = []
    truncated = False
    for config in await _source_configs(session, tenant_id, channel):
        deliveries = await stack.convoy.list_event_deliveries(
            config.convoy_project_id, endpoint_id=config.endpoint_id, params=params
        )
        truncated = truncated or deliveries.truncated
        items += deliveries_for_channel(
            config.channel,
            source_id=config.source_id,
            deliveries=deliveries,
            start=start,
            end=end,
            event_id=event_id,
            status=status,
        )
    items.sort(key=lambda item: (item.received_at, item.delivery_id), reverse=True)
    next_cursor = str(offset + limit) if len(items) > offset + limit else None
    return WebhookDeliveryList(
        items=items[offset : offset + limit], next_cursor=next_cursor, truncated=truncated
    )


async def _medusa_instance(
    session: AsyncSession, tenant_id: uuid.UUID
) -> tuple[Any, Any]:
    attempt_result = await session.execute(
        select(ProvisioningAttempt)
        .where(ProvisioningAttempt.tenant_id == tenant_id)
        .order_by(ProvisioningAttempt.created_at.desc())
    )
    attempt = attempt_result.scalars().first()
    if attempt is None:
        raise IntegrationError("MEDUSA_NOT_AVAILABLE", "No Medusa instance is available")
    resource_result = await session.execute(
        select(TenantResource).where(
            TenantResource.tenant_id == tenant_id,
            TenantResource.attempt_id == attempt.id,
            TenantResource.resource_type == ResourceType.MEDUSA_INSTANCE,
            TenantResource.status == ResourceStatus.READY,
        )
    )
    resource = resource_result.scalars().first()
    if resource is None or not resource.external_id:
        raise IntegrationError("MEDUSA_NOT_AVAILABLE", "No Medusa instance is available")
    secret_result = await session.execute(
        select(SecretReference)
        .where(
            SecretReference.tenant_id == tenant_id,
            SecretReference.secret_name == "medusa_internal_token",
            SecretReference.status == "active",
        )
        .order_by(SecretReference.created_at.desc())
    )
    secret = secret_result.scalars().first()
    return resource, secret


async def ingestion_alerts(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    channel: Channel | None,
    resolved: bool | None,
    limit: int,
    cursor: str | None = None,
    stack: Any,
) -> IngestionAlertList:
    offset = 0
    if cursor:
        try:
            offset = max(0, int(cursor))
        except ValueError:
            offset = 0
    resource, secret = await _medusa_instance(session, tenant_id)
    instance = ExternalRef(str(resource.external_id))
    if secret is not None:
        token = await stack.secret_store.read(secret.store_reference)
        if hasattr(stack.medusa, "_tokens"):
            stack.medusa._tokens[instance.external_id] = token
    rows = await stack.medusa.list_order_alerts(
        instance,
        channel=channel.value if channel else None,
        resolved=resolved,
        limit=offset + limit + 1,
    )
    page_rows = rows[offset : offset + limit]
    items = [
        IngestionAlert(
            id=str(row["id"]),
            order_id=str(row["order_id"]),
            channel=Channel(row["channel"]),
            external_order_id=str(row["external_order_id"]),
            event_id=str(row["event_id"]),
            raw_status=str(row["raw_status"]),
            canonical_status=str(row["canonical_status"]),
            detected_at=row["detected_at"],
            resolved_at=row.get("resolved_at"),
        )
        for row in page_rows
    ]
    next_cursor = str(offset + limit) if len(rows) > offset + limit else None
    return IngestionAlertList(items=items, next_cursor=next_cursor)
