from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename

from admin_api.api.deps import get_operator
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.operators import OperatorRole
from admin_api.main import app
from tests.helpers import ADMIN_HEADERS, tenant_payload


def test_admin_contract_openapi_is_valid() -> None:
    root = Path(__file__).resolve().parents[4]
    spec, _ = read_from_filename(str(root / "specs" / "001-tenant-provisioning" / "contracts" / "admin-api.openapi.yaml"))
    validate(spec)
    assert "/admin/tenants" in spec["paths"]
    assert "/admin/tenants/{tenant_id}" in spec["paths"]


def test_app_exposes_contract_paths() -> None:
    paths = app.openapi()["paths"]
    assert "/admin/tenants" in paths
    assert "/admin/tenants/{tenant_id}" in paths
    assert "/admin/tenants/{tenant_id}/provisioning-attempts" in paths


@pytest.mark.asyncio
async def test_create_tenant_returns_201_with_headers(client, enqueue_calls) -> None:
    headers = {**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())}
    response = await client.post("/admin/tenants", json=tenant_payload(), headers=headers)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "provisioning"
    assert body["channels"][0]["channel"] == "rappi"
    assert body["channels"][0]["credential_status"] == "pending_credentials"
    assert body["current_attempt"]["status"] == "queued"
    assert response.headers["Location"] == f"/admin/tenants/{body['tenant_id']}"
    assert response.headers["Idempotent-Replayed"] == "false"
    assert enqueue_calls and enqueue_calls[0][0] == "provisioning"


@pytest.mark.asyncio
async def test_create_tenant_replay_returns_same_tenant(client) -> None:
    key = str(uuid.uuid4())
    headers = {**ADMIN_HEADERS, "Idempotency-Key": key}
    first = await client.post("/admin/tenants", json=tenant_payload(), headers=headers)
    second = await client.post("/admin/tenants", json=tenant_payload(), headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json()["tenant_id"] == second.json()["tenant_id"]
    assert second.headers["Idempotent-Replayed"] == "true"


@pytest.mark.asyncio
async def test_create_tenant_key_reuse_and_slug_conflict(client) -> None:
    key = str(uuid.uuid4())
    headers = {**ADMIN_HEADERS, "Idempotency-Key": key}
    created = await client.post("/admin/tenants", json=tenant_payload(), headers=headers)
    assert created.status_code == 201

    reused = await client.post(
        "/admin/tenants",
        json=tenant_payload(name="Otro Cliente"),
        headers=headers,
    )
    assert reused.status_code == 409
    assert reused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"

    slug_conflict = await client.post(
        "/admin/tenants",
        json=tenant_payload(),
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert slug_conflict.status_code == 409
    assert slug_conflict.json()["code"] == "TENANT_SLUG_CONFLICT"


@pytest.mark.asyncio
async def test_create_tenant_validation_problem(client) -> None:
    response = await client.post(
        "/admin/tenants",
        json=tenant_payload(channels=[]),
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["errors"]


@pytest.mark.asyncio
async def test_get_tenant_and_attempts(client) -> None:
    created = await client.post(
        "/admin/tenants",
        json=tenant_payload(),
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    body = created.json()
    tenant_id = body["tenant_id"]
    attempt_id = body["current_attempt"]["attempt_id"]

    detail = await client.get(f"/admin/tenants/{tenant_id}", headers=ADMIN_HEADERS)
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["tenant_id"] == tenant_id
    assert detail_body["component_references"]["convoy_project_id"] is None
    assert detail_body["health"] == []

    attempts = await client.get(
        f"/admin/tenants/{tenant_id}/provisioning-attempts", headers=ADMIN_HEADERS
    )
    assert attempts.status_code == 200
    assert attempts.json()["items"][0]["attempt_id"] == attempt_id

    attempt = await client.get(
        f"/admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}",
        headers=ADMIN_HEADERS,
    )
    assert attempt.status_code == 200
    assert attempt.json()["cleanup"]["status"] == "not_required"


@pytest.mark.asyncio
async def test_missing_and_unauthenticated(client) -> None:
    tenant_id = uuid.uuid4()
    missing = await client.get(f"/admin/tenants/{tenant_id}", headers=ADMIN_HEADERS)
    assert missing.status_code == 404
    assert missing.json()["code"] == "TENANT_NOT_FOUND"

    unauthorized = await client.post(
        "/admin/tenants",
        json=tenant_payload(),
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert unauthorized.status_code == 401
    assert unauthorized.json()["code"] == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_forbidden_for_operator_without_permission(client) -> None:
    def viewer() -> OperatorPrincipal:
        return OperatorPrincipal(subject="viewer", role=OperatorRole.READ)

    app.dependency_overrides[get_operator] = viewer
    response = await client.post(
        "/admin/tenants",
        json=tenant_payload(),
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"
