from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from admin_api.domain.channels import Channel
from admin_api.schemas.ingestion import WebhookDelivery, WebhookMetric

SUCCESS_STATUSES = {"success", "delivered", "completed", "complete"}
# Accepted by Convoy and not delivered yet.
PENDING_STATUSES = ("Scheduled", "Processing", "Retry")
FAILED_STATUSES = {"failed", "failure", "discarded", "dead", "retry_exhausted"}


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


def _status(
    delivery: dict[str, Any],
) -> Literal["received", "delivered", "failed", "discarded"]:
    value = str(delivery.get("status") or delivery.get("state") or "received").lower()
    if value in SUCCESS_STATUSES:
        return "delivered"
    if value in FAILED_STATUSES:
        return "failed"
    if value in {"retry", "retrying", "pending", "processing"}:
        return "received"
    if value == "discarded":
        return "discarded"
    if value in {"received", "delivered", "failed"}:
        return value  # type: ignore[return-value]
    return "received"


def is_exhausted(delivery: dict[str, Any]) -> bool:
    """Whether Convoy will not try the delivery again."""
    return _status(delivery) == "failed"


async def count_pending(convoy: Any, *, project_id: str, endpoint_id: str) -> int:
    """Up to the number of records that one query reads."""
    deliveries = await convoy.list_event_deliveries(
        project_id, endpoint_id=endpoint_id, params={"status": list(PENDING_STATUSES)}
    )
    return sum(1 for delivery in deliveries if delivery.get("status") in PENDING_STATUSES)


def finished_at(delivery: dict[str, Any]) -> datetime | None:
    return _timestamp(delivery.get("updated_at")) or _timestamp(delivery.get("created_at"))


def metrics_for_channel(
    channel: str,
    *,
    source_id: str,
    events: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    start: datetime,
    end: datetime,
) -> WebhookMetric:
    selected_events = [
        event
        for event in events
        if event.get("source_id") == source_id
        and _in_range(_timestamp(event.get("created_at")), start, end)
    ]
    event_ids = {str(event.get("id")) for event in selected_events if event.get("id")}
    selected_deliveries = [
        delivery
        for delivery in deliveries
        if (
            str(delivery.get("event_id")) in event_ids
            and _in_range(_timestamp(delivery.get("created_at")), start, end)
        )
    ]
    delivered = sum(1 for item in selected_deliveries if _status(item) == "delivered")
    failed_items = [item for item in selected_deliveries if _status(item) == "failed"]
    retried = sum(1 for item in selected_deliveries if _attempts(item) > 1)
    last_error = None
    for item in reversed(failed_items):
        error = item.get("last_error") or item.get("error") or item.get("error_message")
        if error:
            last_error = str(error)
            break
    return WebhookMetric(
        channel=Channel(channel),
        received=len(selected_events),
        delivered=delivered,
        failed=len(failed_items),
        retried=retried,
        last_error=last_error,
    )


def deliveries_for_channel(
    channel: str,
    *,
    source_id: str,
    events: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    event_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[WebhookDelivery]:
    events_by_id = {
        str(event.get("id")): event
        for event in events
        if event.get("id") and event.get("source_id") == source_id
    }
    result: list[WebhookDelivery] = []
    for delivery in deliveries:
        delivery_event = str(delivery.get("event_id") or "")
        if event_id and delivery_event != event_id:
            continue
        if delivery_event not in events_by_id:
            continue
        normalized_status = _status(delivery)
        if status and normalized_status != status:
            continue
        event = events_by_id[delivery_event]
        received_at = _timestamp(event.get("created_at")) or _timestamp(
            delivery.get("created_at")
        )
        if received_at is None:
            continue
        delivered_at = (
            _timestamp(delivery.get("updated_at") or delivery.get("delivered_at"))
            if normalized_status == "delivered"
            else None
        )
        result.append(
            WebhookDelivery(
                event_id=delivery_event,
                channel=Channel(channel),
                delivery_id=str(delivery.get("id") or delivery.get("delivery_id") or ""),
                status=normalized_status,
                attempts=_attempts(delivery),
                last_error=(
                    str(delivery.get("last_error") or delivery.get("error"))
                    if delivery.get("last_error") or delivery.get("error")
                    else None
                ),
                received_at=received_at,
                delivered_at=delivered_at,
            )
        )
        if len(result) >= limit:
            break
    return result
