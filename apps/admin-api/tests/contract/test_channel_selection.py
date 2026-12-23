from __future__ import annotations

import uuid

import pytest

from tests.helpers import ADMIN_HEADERS, tenant_payload


@pytest.mark.asyncio
async def test_channel_selection_is_exposed_and_unselected_is_absent(client) -> None:
    created = await client.post(
        "/admin/tenants",
        json=tenant_payload(channels=["rappi", "pedidosya"]),
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert created.status_code == 201
    tenant_id = created.json()["tenant_id"]
    detail = await client.get(f"/admin/tenants/{tenant_id}", headers=ADMIN_HEADERS)
    assert detail.status_code == 200
    channels = {item["channel"]: item["credential_status"] for item in detail.json()["channels"]}
    assert channels == {
        "rappi": "pending_credentials",
        "pedidosya": "pending_credentials",
    }
    assert "glovo" not in channels


@pytest.mark.asyncio
async def test_channel_validation_rejects_empty_and_duplicate_lists(client) -> None:
    for payload in (
        tenant_payload(channels=[]),
        tenant_payload(channels=["rappi", "rappi"]),
        tenant_payload(channels=["unknown-channel"]),
    ):
        response = await client.post(
            "/admin/tenants",
            json=payload,
            headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert response.status_code == 422
        assert response.json()["code"] == "VALIDATION_ERROR"
