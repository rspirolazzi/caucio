from __future__ import annotations

import pytest

from admin_api.domain.channels import Channel
from admin_api.services.ingestion.channel_profiles import TEST_FORMAT, get_channel_profile
from admin_api.services.ingestion.source_config import get_source_config
from tests.helpers import intake_tenant, run_attempt


@pytest.mark.asyncio
async def test_exhausted_delivery_is_visible_and_recovered_event_creates_one_order(
    db_session, settings, fake_stack, client
) -> None:
    result = await intake_tenant(db_session, channels=["rappi"])
    await run_attempt(
        db_session,
        attempt_id=result.attempt.id,
        stack=fake_stack,
        settings=settings,
    )
    config = await get_source_config(db_session, result.tenant.id, Channel.RAPPI)
    assert config is not None
    assert config.retry_policy == get_channel_profile(Channel.RAPPI, TEST_FORMAT).retry_policy
    project = fake_stack.state.convoy
    project["events"] = [
        {
            "id": "evt-exhausted",
            "source_id": config.source_id,
            "created_at": "2026-01-01T10:00:00Z",
        },
        {
            "id": "evt-recovered",
            "source_id": config.source_id,
            "created_at": "2026-01-01T11:00:00Z",
        },
    ]
    project["event_deliveries"] = [
        {
            "id": "del-exhausted",
            "endpoint_id": config.endpoint_id,
            "event_id": "evt-exhausted",
            "status": "failed",
            "num_trials": 5,
            "last_error": "Medusa unavailable after 5 attempts",
            "created_at": "2026-01-01T10:00:01Z",
            "updated_at": "2026-01-01T10:08:00Z",
        },
        {
            "id": "del-recovered",
            "endpoint_id": config.endpoint_id,
            "event_id": "evt-recovered",
            "status": "success",
            "num_trials": 3,
            "created_at": "2026-01-01T11:00:01Z",
            "updated_at": "2026-01-01T11:02:00Z",
        },
    ]
    headers = {"Authorization": "Bearer test-token"}
    metrics = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-metrics",
        headers=headers,
        params={"channel": "rappi", "from": "2026-01-01T00:00:00Z", "to": "2026-01-02T00:00:00Z"},
    )
    item = metrics.json()["items"][0]
    assert item["failed"] == 1
    assert item["delivered"] == 1
    assert item["retried"] == 2
    assert item["last_error"] == "Medusa unavailable after 5 attempts"

    deliveries = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-deliveries",
        headers=headers,
        params={"channel": "rappi", "event_id": "evt-exhausted"},
    )
    exhausted = deliveries.json()["items"][0]
    assert exhausted["status"] == "failed"
    assert exhausted["attempts"] == 5
    assert exhausted["last_error"] == "Medusa unavailable after 5 attempts"

    order = {
        "event_id": "evt-recovered",
        "channel": "rappi",
        "external_order_id": "R-RECOVERED",
        "status": "READY",
        "raw_status": "ready",
        "mapping_missing": False,
        "total": 10,
        "currency": "ars",
    }
    first = await fake_stack.medusa.upsert_order(str(result.tenant.id), order)
    second = await fake_stack.medusa.upsert_order(str(result.tenant.id), order)
    assert first["id"] == second["id"]
    assert len(fake_stack.state.medusa_orders[str(result.tenant.id)]) == 1
