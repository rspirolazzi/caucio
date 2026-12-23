from __future__ import annotations

import time
import uuid

import pytest

from tests.helpers import ADMIN_HEADERS, tenant_payload


@pytest.mark.asyncio
async def test_create_tenant_responds_under_five_seconds(client, enqueue_calls) -> None:
    started = time.perf_counter()
    response = await client.post(
        "/admin/tenants",
        json=tenant_payload(name="Cliente Performance"),
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    elapsed = time.perf_counter() - started
    assert response.status_code == 201
    assert elapsed < 5.0


@pytest.mark.asyncio
async def test_five_tenants_can_be_created(client, enqueue_calls) -> None:
    tenant_ids: set[str] = set()
    for index in range(5):
        response = await client.post(
            "/admin/tenants",
            json=tenant_payload(
                name=f"Cliente Escala {index}",
                channels=["rappi"] if index % 2 == 0 else ["pedidosya", "glovo"],
            ),
            headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert response.status_code == 201
        tenant_ids.add(response.json()["tenant_id"])
    assert len(tenant_ids) == 5
