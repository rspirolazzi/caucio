from __future__ import annotations

import uuid

import pytest

from admin_api.integrations.fakes import build_fake_stack
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.provisioning.orchestrator import ProvisioningFailed
from admin_api.services.provisioning.rollback import cleanup_attempt
from tests.helpers import ADMIN_HEADERS, run_attempt, tenant_payload


async def _failed_tenant(client, session_factory, settings, name: str) -> dict:
    response = await client.post(
        "/admin/tenants",
        json=tenant_payload(name=name),
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert response.status_code == 201
    body = response.json()
    attempt_id = uuid.UUID(body["current_attempt"]["attempt_id"])
    tenant_id = uuid.UUID(body["tenant_id"])
    stack = build_fake_stack("convoy_endpoint")
    async with session_factory() as session:
        with pytest.raises(ProvisioningFailed):
            await run_attempt(
                session, attempt_id=attempt_id, stack=stack, settings=settings
            )
        assert await cleanup_attempt(session, attempt_id=attempt_id, stack=stack)
    return {"tenant_id": tenant_id, "attempt_id": attempt_id, "stack": stack}


@pytest.mark.asyncio
async def test_retry_creates_new_attempt_after_cleanup(
    client, session_factory, settings, enqueue_calls
) -> None:
    failed = await _failed_tenant(client, session_factory, settings, "Cliente Retry API")
    retry_key = str(uuid.uuid4())
    retry = await client.post(
        f"/admin/tenants/{failed['tenant_id']}/provisioning-attempts",
        headers={**ADMIN_HEADERS, "Idempotency-Key": retry_key},
    )
    assert retry.status_code == 201
    body = retry.json()
    assert body["status"] == "queued"
    assert body["attempt_id"] != str(failed["attempt_id"])
    assert retry.headers["Location"] == (
        f"/admin/tenants/{failed['tenant_id']}/provisioning-attempts/{body['attempt_id']}"
    )
    assert any(kind == "provisioning" for kind, _ in enqueue_calls)

    replay = await client.post(
        f"/admin/tenants/{failed['tenant_id']}/provisioning-attempts",
        headers={**ADMIN_HEADERS, "Idempotency-Key": retry_key},
    )
    assert replay.status_code == 201
    assert replay.json()["attempt_id"] == body["attempt_id"]

    detail = await client.get(
        f"/admin/tenants/{failed['tenant_id']}", headers=ADMIN_HEADERS
    )
    assert detail.status_code == 200
    assert detail.json()["status"] == "provisioning"
    assert detail.json()["current_attempt"]["attempt_id"] == body["attempt_id"]


@pytest.mark.asyncio
async def test_retry_is_rejected_while_cleanup_is_pending(
    client, session_factory, settings
) -> None:
    response = await client.post(
        "/admin/tenants",
        json=tenant_payload(name="Cliente Cleanup Pendiente"),
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    tenant_id = response.json()["tenant_id"]
    attempt_id = uuid.UUID(response.json()["current_attempt"]["attempt_id"])
    stack = build_fake_stack("convoy_endpoint")
    async with session_factory() as session:
        with pytest.raises(ProvisioningFailed):
            await run_attempt(
                session, attempt_id=attempt_id, stack=stack, settings=settings
            )
        # Deliberately do not clean up before retrying.
    retry = await client.post(
        f"/admin/tenants/{tenant_id}/provisioning-attempts",
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert retry.status_code == 409
    assert retry.json()["code"] == "CLEANUP_REQUIRED"


@pytest.mark.asyncio
async def test_cleanup_retry_endpoint_and_cleanup_not_required(
    client, session_factory, settings, monkeypatch, enqueue_calls
) -> None:
    response = await client.post(
        "/admin/tenants",
        json=tenant_payload(name="Cliente Cleanup Retry"),
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    tenant_id = response.json()["tenant_id"]
    attempt_id = uuid.UUID(response.json()["current_attempt"]["attempt_id"])
    stack = build_fake_stack("convoy_endpoint")
    async with session_factory() as session:
        with pytest.raises(ProvisioningFailed):
            await run_attempt(
                session, attempt_id=attempt_id, stack=stack, settings=settings
            )

        original_delete = stack.convoy.delete_tenant

        async def fail_delete(project_ref, slug):
            raise IntegrationError("CONVOY_UNAVAILABLE", "temporary cleanup failure")

        monkeypatch.setattr(stack.convoy, "delete_tenant", fail_delete)
        assert not await cleanup_attempt(session, attempt_id=attempt_id, stack=stack)
        retry_cleanup = await client.post(
            f"/admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}/cleanup-retries",
            headers=ADMIN_HEADERS,
        )
        assert retry_cleanup.status_code == 202
        assert retry_cleanup.json()["cleanup"]["status"] == "pending"
        assert any(kind == "cleanup" for kind, _ in enqueue_calls)
        monkeypatch.setattr(stack.convoy, "delete_tenant", original_delete)
        assert await cleanup_attempt(session, attempt_id=attempt_id, stack=stack)

    no_cleanup = await client.post(
        f"/admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}/cleanup-retries",
        headers=ADMIN_HEADERS,
    )
    assert no_cleanup.status_code == 409
    assert no_cleanup.json()["code"] == "CLEANUP_NOT_REQUIRED"
    assert attempt_id is not None
