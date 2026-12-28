"""Tell each tenant about the webhooks that Convoy gave up on."""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.logging import get_logger
from admin_api.domain.notifications import NotificationTenant
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.convoy_read import finished_at, is_exhausted
from admin_api.integrations.protocols import ExternalRef, IntegrationError
from admin_api.services.ingestion.delivery_queries import (
    _medusa_instance,
    _source_configs,
)
from admin_api.services.notifications.gateway import aware

logger = get_logger(__name__)

# Covers the retries of Convoy and some hours without this task. Repeating a report is
# harmless: the tenant keeps one event for each channel, reason and hour.
LOOKBACK = timedelta(hours=6)
# Convoy does not accept a time zone in its filters.
CONVOY_DATE = "%Y-%m-%dT%H:%M:%S"


def _reason(delivery: dict[str, Any]) -> str:
    """A code of ours: the text of the provider could have data of the buyer."""
    discarded = str(delivery.get("status")).lower() == "discarded"
    return "DELIVERY_DISCARDED" if discarded else "DELIVERY_EXHAUSTED"


def group_failures(
    deliveries: list[dict[str, Any]], channels: dict[str, str], *, since: datetime
) -> list[dict[str, Any]]:
    """Count the exhausted deliveries by channel, reason and hour. `channels` is by source."""
    groups: Counter[tuple[str, str, datetime]] = Counter()
    for delivery in deliveries:
        channel = channels.get(str(delivery.get("source_id")))
        failed_at = finished_at(delivery)
        if channel is None or failed_at is None or failed_at < since or not is_exhausted(delivery):
            continue
        hour = failed_at.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        groups[(channel, _reason(delivery), hour)] += 1
    return [
        {"channel": channel, "reason": reason, "count": count, "window_start": hour.isoformat()}
        for (channel, reason, hour), count in sorted(groups.items())
    ]


async def _report_tenant(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    stack: Any,
    now: datetime,
    reactivated_at: datetime | None,
) -> int:
    since = now - LOOKBACK
    if reactivated_at is not None:
        # What failed during a suspension is not reported afterwards.
        since = max(since, aware(reactivated_at))
    failures: list[dict[str, Any]] = []
    for config in await _source_configs(session, tenant_id, None):
        deliveries = await stack.convoy.list_event_deliveries(
            config.convoy_project_id,
            endpoint_id=config.endpoint_id,
            params={
                "status": ["Failure", "Discarded"],
                "startDate": since.strftime(CONVOY_DATE),
                # The clocks of both hosts can differ a little.
                "endDate": (now + timedelta(minutes=5)).strftime(CONVOY_DATE),
            },
        )
        channels = {config.source_id: config.channel.value}
        failures += group_failures(deliveries, channels, since=since)
    if not failures:
        return 0
    resource, secret = await _medusa_instance(session, tenant_id)
    token = await stack.secret_store.read(secret.store_reference) if secret else None
    for failure in failures:
        await stack.medusa.report_ingestion_failure(
            ExternalRef(str(resource.external_id)), failure, internal_token=token
        )
    return len(failures)


async def report_ingestion_failures(
    session: AsyncSession, *, stack: Any, now: datetime | None = None
) -> dict[str, int]:
    """A tenant that fails does not stop the others: the next run tries it again."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    tenants = await session.execute(
        select(Tenant.id, NotificationTenant.reactivated_at)
        .join(NotificationTenant, NotificationTenant.tenant_id == Tenant.id)
        .where(Tenant.status == TenantStatus.ACTIVE, NotificationTenant.suspended_at.is_(None))
        .order_by(Tenant.created_at)
    )
    summary = {"reported": 0, "failed": 0}
    for tenant_id, reactivated_at in tenants.all():
        try:
            summary["reported"] += await _report_tenant(
                session, tenant_id, stack=stack, now=now, reactivated_at=reactivated_at
            )
        except IntegrationError as exc:
            summary["failed"] += 1
            logger.warning(
                "ingestion_failures_not_reported", tenant_id=str(tenant_id), error_code=exc.code
            )
            if exc.code == "CONVOY_UNAVAILABLE":
                # Convoy is shared: each tenant would only wait for the same timeout.
                break
    return summary
