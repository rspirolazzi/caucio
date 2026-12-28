from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from admin_api.domain.channels import Channel
from admin_api.integrations.protocols import RecordList
from admin_api.schemas.ingestion import WebhookDelivery, WebhookMetric

Outcome = Literal["received", "delivered", "failed", "discarded"]
SUCCESS_STATUSES = {"success", "delivered", "completed", "complete"}
# Accepted by Convoy and not delivered yet.
PENDING_STATUSES = ("Scheduled", "Processing", "Retry")
FAILED_STATUSES = {"failed", "failure", "dead", "retry_exhausted"}
CONVOY_STATUSES: dict[str, tuple[str, ...]] = {
    "received": PENDING_STATUSES,
    "delivered": ("Success",),
    "failed": ("Failure",),
    "discarded": ("Discarded",),
}
ALWAYS = datetime(1970, 1, 1, tzinfo=UTC)


def convoy_period(start: datetime, end: datetime) -> dict[str, str]:
    """Without dates, Convoy only answers the last seven days. It does not accept a time zone."""
    # A delivery is created after its event, and the clocks of both hosts can differ a little.
    end += timedelta(minutes=5)
    return {
        name: value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
        for name, value in (("startDate", start), ("endDate", end))
    }


def _timestamp(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        return None


def _in_range(value: datetime | None, start: datetime, end: datetime) -> bool:
    return value is None or start <= value <= end


def _attempts(delivery: dict[str, Any]) -> int:
    for key in ("num_trials", "attempts", "tries"):
        value = delivery.get(key)
        if value is not None:
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0
    return 0


def _status(delivery: dict[str, Any]) -> Outcome:
    value = str(delivery.get("status") or delivery.get("state") or "").lower()
    if value in SUCCESS_STATUSES:
        return "delivered"
    if value in FAILED_STATUSES:
        return "failed"
    return "discarded" if value == "discarded" else "received"


def _error(delivery: dict[str, Any]) -> str | None:
    error = delivery.get("last_error") or delivery.get("error")
    return str(error) if error else None


def is_exhausted(delivery: dict[str, Any]) -> bool:
    """Whether Convoy will not try the delivery again."""
    return _status(delivery) in ("failed", "discarded")


async def count_pending(convoy: Any, *, project_id: str, endpoint_id: str) -> int:
    """Up to the number of records that one query reads."""
    deliveries = await convoy.list_event_deliveries(
        project_id,
        endpoint_id=endpoint_id,
        params={"status": list(PENDING_STATUSES), **convoy_period(ALWAYS, datetime.now(UTC))},
    )
    return sum(1 for delivery in deliveries if delivery.get("status") in PENDING_STATUSES)


def finished_at(delivery: dict[str, Any]) -> datetime | None:
    return _timestamp(delivery.get("updated_at")) or _timestamp(delivery.get("created_at"))


def metrics_for_channel(
    channel: Channel,
    *,
    source_id: str,
    events: RecordList,
    deliveries: RecordList,
    start: datetime,
    end: datetime,
) -> WebhookMetric:
    """Of what was received in the period, even if it was delivered later."""
    # What the channel sent again is accepted and never delivered.
    event_ids = {
        str(event.get("id"))
        for event in events
        if event.get("source_id") == source_id
        and not event.get("is_duplicate_event")
        and _in_range(_timestamp(event.get("created_at")), start, end)
    }
    selected = [item for item in deliveries if str(item.get("event_id")) in event_ids]
    outcomes = Counter(_status(item) for item in selected)
    # The newest first.
    errors = (_error(item) for item in selected if is_exhausted(item))
    return WebhookMetric(
        channel=channel,
        received=len(event_ids),
        delivered=outcomes["delivered"],
        failed=outcomes["failed"],
        discarded=outcomes["discarded"],
        retried=sum(1 for item in selected if _attempts(item) > 1),
        last_error=next((error for error in errors if error), None),
        truncated=events.truncated or deliveries.truncated,
    )


def deliveries_for_channel(
    channel: Channel,
    *,
    source_id: str,
    deliveries: RecordList,
    start: datetime,
    end: datetime,
    event_id: str | None = None,
    status: str | None = None,
) -> list[WebhookDelivery]:
    result: list[WebhookDelivery] = []
    for delivery in deliveries:
        event = delivery.get("event_metadata") or {}
        received_at = _timestamp(event.get("created_at")) or _timestamp(delivery.get("created_at"))
        outcome = _status(delivery)
        delivery_event = str(delivery.get("event_id") or "")
        if (
            received_at is None
            or not start <= received_at <= end
            or delivery.get("source_id", source_id) != source_id
            or (event_id and delivery_event != event_id)
            or (status and outcome != status)
        ):
            continue
        result.append(
            WebhookDelivery(
                event_id=delivery_event,
                channel=channel,
                delivery_id=str(delivery.get("id") or ""),
                status=outcome,
                attempts=_attempts(delivery),
                last_error=_error(delivery),
                received_at=received_at,
                delivered_at=finished_at(delivery) if outcome == "delivered" else None,
            )
        )
    return result
