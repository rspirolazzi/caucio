from __future__ import annotations

import pytest

from admin_api.domain.channels import Channel
from admin_api.services.ingestion.source_config import get_source_config
from tests.helpers import intake_tenant, run_attempt


async def _provisioned(db_session, settings, stack):
    result = await intake_tenant(db_session, channels=["rappi"])
    await run_attempt(
        db_session,
        attempt_id=result.attempt.id,
        stack=stack,
        settings=settings,
    )
    config = await get_source_config(db_session, result.tenant.id, Channel.RAPPI)
    assert config is not None
    project = stack.state.convoy
    project["events"] = [
        {
            "id": "evt-1",
            "source_id": config.source_id,
            "created_at": "2026-01-01T10:00:00Z",
        },
        {
            "id": "evt-2",
            "source_id": config.source_id,
            "created_at": "2026-01-01T11:00:00Z",
        },
    ]
    project["event_deliveries"] = [
        {
            "id": "del-1",
            "endpoint_id": config.endpoint_id,
            "event_id": "evt-1",
            "status": "success",
            "num_trials": 1,
            "created_at": "2026-01-01T10:00:01Z",
            "updated_at": "2026-01-01T10:00:02Z",
        },
        {
            "id": "del-2",
            "endpoint_id": config.endpoint_id,
            "event_id": "evt-2",
            "status": "failed",
            "num_trials": 3,
            "last_error": "Medusa returned 500",
            "created_at": "2026-01-01T11:00:01Z",
            "updated_at": "2026-01-01T11:00:05Z",
        },
    ]
    return result, config


@pytest.mark.asyncio
async def test_webhook_metrics_are_aggregated_from_convoy(
    db_session, settings, fake_stack, client
) -> None:
    result, _ = await _provisioned(db_session, settings, fake_stack)
    response = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-metrics",
        headers={"Authorization": "Bearer test-token"},
        params={"channel": "rappi", "from": "2026-01-01T00:00:00Z", "to": "2026-01-02T00:00:00Z"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["tenant_id"] == str(result.tenant.id)
    assert data["from"].startswith("2026-01-01T00:00:00")
    assert data["items"] == [
        {
            "channel": "rappi",
            "received": 2,
            "delivered": 1,
            "failed": 1,
            "retried": 1,
            "last_error": "Medusa returned 500",
        }
    ]


@pytest.mark.asyncio
async def test_webhook_deliveries_filter_by_status_and_event(
    db_session, settings, fake_stack, client
) -> None:
    result, _ = await _provisioned(db_session, settings, fake_stack)
    headers = {"Authorization": "Bearer test-token"}
    response = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-deliveries",
        headers=headers,
        params={"channel": "rappi", "status": "failed"},
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["delivery_id"] == "del-2"
    assert items[0]["attempts"] == 3
    assert items[0]["last_error"] == "Medusa returned 500"
    assert items[0]["status"] == "failed"
    assert items[0]["channel"] == "rappi"

    by_event = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-deliveries",
        headers=headers,
        params={"channel": "rappi", "event_id": "evt-1"},
    )
    assert [item["event_id"] for item in by_event.json()["items"]] == ["evt-1"]

    limited = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-deliveries",
        headers=headers,
        params={"channel": "rappi", "limit": 1},
    )
    assert len(limited.json()["items"]) == 1
    assert limited.json()["next_cursor"] == "1"
    next_page = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-deliveries",
        headers=headers,
        params={"channel": "rappi", "limit": 1, "cursor": "1"},
    )
    assert len(next_page.json()["items"]) == 1
    assert next_page.json()["items"][0]["delivery_id"] != limited.json()["items"][0]["delivery_id"]


@pytest.mark.asyncio
async def test_tenants_of_the_shared_project_never_see_each_other(
    db_session, settings, fake_stack, client
) -> None:
    busy, config = await _provisioned(db_session, settings, fake_stack)
    quiet = await intake_tenant(db_session, name="Otra Tienda", channels=["rappi"])
    await run_attempt(
        db_session, attempt_id=quiet.attempt.id, stack=fake_stack, settings=settings
    )
    other = await get_source_config(db_session, quiet.tenant.id, Channel.RAPPI)
    assert other.convoy_project_id == config.convoy_project_id
    assert other.source_id != config.source_id
    headers = {"Authorization": "Bearer test-token"}
    period = {"from": "2026-01-01T00:00:00Z", "to": "2026-01-02T00:00:00Z"}
    for tenant, received in ((busy.tenant, 2), (quiet.tenant, 0)):
        url = f"/admin/tenants/{tenant.id}"
        metrics = await client.get(f"{url}/webhook-metrics", headers=headers, params=period)
        assert metrics.json()["items"][0]["received"] == received
        assert metrics.json()["items"][0]["failed"] == received // 2
        deliveries = await client.get(f"{url}/webhook-deliveries", headers=headers)
        assert len(deliveries.json()["items"]) == received
