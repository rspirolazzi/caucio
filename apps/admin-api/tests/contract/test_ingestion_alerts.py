from __future__ import annotations

import pytest

from tests.helpers import intake_tenant, run_attempt


async def _tenant_with_alerts(db_session, settings, stack):
    result = await intake_tenant(db_session, channels=["rappi"])
    await run_attempt(
        db_session,
        attempt_id=result.attempt.id,
        stack=stack,
        settings=settings,
    )
    stack.state.medusa_order_alerts.extend(
        [
            {
                "id": "alert-1",
                "order_id": "order-1",
                "tenant_id": str(result.tenant.id),
                "channel": "rappi",
                "external_order_id": "R-1",
                "event_id": "evt-1",
                "raw_status": "nuevo",
                "canonical_status": "CREATED",
                "detected_at": "2026-01-01T10:00:00Z",
                "resolved_at": None,
            },
            {
                "id": "alert-2",
                "order_id": "order-2",
                "tenant_id": str(result.tenant.id),
                "channel": "rappi",
                "external_order_id": "R-2",
                "event_id": "evt-2",
                "raw_status": "otro",
                "canonical_status": "CREATED",
                "detected_at": "2026-01-02T10:00:00Z",
                "resolved_at": "2026-01-03T10:00:00Z",
            },
        ]
    )
    return result


@pytest.mark.asyncio
async def test_ingestion_alerts_read_from_tenant_medusa_with_filters(
    db_session, settings, fake_stack, client
) -> None:
    result = await _tenant_with_alerts(db_session, settings, fake_stack)
    headers = {"Authorization": "Bearer test-token"}
    response = await client.get(
        f"/admin/tenants/{result.tenant.id}/ingestion-alerts",
        headers=headers,
        params={"channel": "rappi", "resolved": "false"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert [item["id"] for item in data["items"]] == ["alert-1"]
    assert data["items"][0]["canonical_status"] == "CREATED"
    assert data["items"][0]["raw_status"] == "nuevo"
    assert data["items"][0]["detected_at"].startswith("2026-01-01")
    assert "token" not in response.text

    resolved = await client.get(
        f"/admin/tenants/{result.tenant.id}/ingestion-alerts",
        headers=headers,
        params={"channel": "rappi", "resolved": "true"},
    )
    assert [item["id"] for item in resolved.json()["items"]] == ["alert-2"]

    limited = await client.get(
        f"/admin/tenants/{result.tenant.id}/ingestion-alerts",
        headers=headers,
        params={"channel": "rappi", "limit": 1},
    )
    assert len(limited.json()["items"]) == 1
    assert limited.json()["next_cursor"] == "1"
    next_page = await client.get(
        f"/admin/tenants/{result.tenant.id}/ingestion-alerts",
        headers=headers,
        params={"channel": "rappi", "limit": 1, "cursor": "1"},
    )
    assert len(next_page.json()["items"]) == 1
    assert next_page.json()["items"][0]["id"] != limited.json()["items"][0]["id"]
