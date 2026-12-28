from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from admin_api.integrations.convoy import ConvoyAdapter
from admin_api.integrations.convoy_read import _status, is_exhausted
from admin_api.services.notifications.ingestion_failures import group_failures

SINCE = datetime(2026, 1, 1, 6, tzinfo=UTC)
CHANNELS = {"src-rappi": "rappi", "src-glovo": "glovo"}


def delivery(status: str = "Failure", at: str = "2026-01-01T10:05:00Z", source: str = "src-rappi"):
    """As Convoy answers it. The body of the webhook has data of the buyer."""
    return {
        "uid": "del", "status": status, "description": "Retry limit exceeded",
        "source_metadata": {"uid": source},
        "metadata": {"num_trials": 5, "data": {"email": "ana@example.com"}},
        "created_at": "2026-01-01T09:50:00Z", "updated_at": at,
    }


def page(items: list[dict], cursor: str = "") -> httpx.Response:
    pagination = {"has_next_page": bool(cursor), "next_page_cursor": cursor}
    return httpx.Response(200, json={"data": {"content": items, "pagination": pagination}})


async def read(*responses: httpx.Response) -> tuple[list[dict], respx.Route]:
    with respx.mock:
        route = respx.get("http://convoy.test/api/v1/projects/p/eventdeliveries")
        route.side_effect = list(responses)
        adapter = ConvoyAdapter(base_url="http://convoy.test", token="t")
        records = await adapter.list_event_deliveries(
            "p", endpoint_id="e", params={"status": ["Failure"]}
        )
        return records, route


@pytest.mark.asyncio
async def test_only_exhausted_deliveries_are_counted() -> None:
    records, _ = await read(page([
        delivery(), delivery("Discarded"), delivery("Retry"), delivery("Scheduled"),
        delivery("Processing"), delivery("Success"), delivery(source="other"),
        delivery(at="2026-01-01T05:59:00Z"),
    ]))
    groups = group_failures(records, CHANNELS, since=SINCE)
    assert [(group["reason"], group["count"]) for group in groups] == [
        ("DELIVERY_DISCARDED", 1), ("DELIVERY_EXHAUSTED", 1),
    ]
    assert all(set(group) == {"channel", "reason", "count", "window_start"} for group in groups)
    assert "ana@" not in str(groups)


def test_the_panel_and_the_report_agree() -> None:
    """The panel shows the discarded ones apart, and the tenant is told about both."""
    records = [{"status": status} for status in ("Failure", "Discarded", "Success", "Retry")]
    assert [_status(record) for record in records] == [
        "failed", "discarded", "delivered", "received",
    ]
    assert [is_exhausted(record) for record in records] == [True, True, False, False]


@pytest.mark.asyncio
async def test_grouped_by_channel_and_hour_and_the_same_in_each_run() -> None:
    items = [
        delivery(at="2026-01-01T10:00:00Z"), delivery(at="2026-01-01T10:59:59.9Z"),
        delivery(at="2026-01-01T11:00:00Z"), delivery(source="src-glovo"),
    ]
    records, _ = await read(page(items))
    groups = group_failures(records, CHANNELS, since=SINCE)
    assert [(group["channel"], group["window_start"], group["count"]) for group in groups] == [
        ("glovo", "2026-01-01T10:00:00+00:00", 1),
        ("rappi", "2026-01-01T10:00:00+00:00", 2),
        ("rappi", "2026-01-01T11:00:00+00:00", 1),
    ]
    # The tenant joins the reports by these values, so a later run must not move them.
    again = group_failures(records[::-1], CHANNELS, since=SINCE + timedelta(minutes=1))
    assert again == groups


@pytest.mark.asyncio
async def test_every_page_of_convoy_is_read() -> None:
    records, route = await read(page([delivery()], "next"), page([delivery("Discarded")]))
    assert [(item["id"], item["num_trials"], item["source_id"]) for item in records] == [
        ("del", 5, "src-rappi")
    ] * 2
    first, second = (call.request.url.params for call in route.calls)
    assert first["status"] == "Failure" and "next_page_cursor" not in first
    assert second["next_page_cursor"] == "next"
