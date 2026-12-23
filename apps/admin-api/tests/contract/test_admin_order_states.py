from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename

from admin_api.main import app
from tests.helpers import ADMIN_HEADERS, intake_tenant, run_attempt

ROOT = Path(__file__).resolve().parents[4]


def test_admin_order_states_openapi_and_app_paths() -> None:
    spec, _ = read_from_filename(
        str(ROOT / "specs" / "003-order-state-management" / "contracts" / "admin-order-states.openapi.yaml")
    )
    validate(spec)
    paths = app.openapi()["paths"]
    assert "/admin/tenants/{tenant_id}/order-states" in paths
    assert "/admin/tenants/{tenant_id}/order-states/versions" in paths


@pytest.mark.asyncio
async def test_order_states_requires_authentication(client) -> None:
    tenant_id = uuid.uuid4()
    response = await client.get(f"/admin/tenants/{tenant_id}/order-states")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_provisioning_custom_states_and_admin_catalog(
    client, db_session, fake_stack, settings
) -> None:
    result = await intake_tenant(
        db_session,
        name="Cliente Estados",
        order_states=[
            {
                "code": "PREPARADO",
                "label": "Preparado",
                "action": "add",
                "after": "IN_PREPARATION",
            }
        ],
    )
    await run_attempt(
        db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
    )

    response = await client.get(
        f"/admin/tenants/{result.tenant.id}/order-states", headers=ADMIN_HEADERS
    )
    assert response.status_code == 200
    body = response.json()
    assert body["tenant_id"] == str(result.tenant.id)
    assert body["version"] == 2
    assert body["base_version"] == 1
    assert body["source"] == "custom"
    assert body["active"] is True
    codes = [state["code"] for state in body["states"]]
    assert "PREPARADO" in codes
    assert codes.index("PREPARADO") == codes.index("IN_PREPARATION") + 1
    assert any(
        transition["from"] == "IN_PREPARATION" and transition["to"] == "PREPARADO"
        for transition in body["transitions"]
    )
    assert any(
        transition["from"] == "PREPARADO" and transition["to"] == "READY"
        for transition in body["transitions"]
    )

    versions = await client.get(
        f"/admin/tenants/{result.tenant.id}/order-states/versions",
        headers=ADMIN_HEADERS,
    )
    assert versions.status_code == 200
    assert [item["version"] for item in versions.json()["items"]] == [2, 1]
    assert versions.json()["items"][1]["active"] is False


@pytest.mark.asyncio
async def test_create_catalog_version_replay_conflict_and_validation(
    client, db_session, fake_stack, settings
) -> None:
    result = await intake_tenant(
        db_session,
        name="Cliente Versiones",
        order_states=[
            {
                "code": "PREPARADO",
                "label": "Preparado",
                "action": "add",
                "after": "IN_PREPARATION",
            }
        ],
    )
    await run_attempt(
        db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
    )
    key = str(uuid.uuid4())
    payload = {
        "base_version": 2,
        "states": [
            {
                "code": "LISTO",
                "label": "Listo",
                "action": "replace",
                "replaces_code": "READY",
            }
        ],
        "notes": "Reemplazo de READY",
    }
    created = await client.post(
        f"/admin/tenants/{result.tenant.id}/order-states",
        json=payload,
        headers={**ADMIN_HEADERS, "Idempotency-Key": key},
    )
    assert created.status_code == 201
    assert created.json()["version"] == 3
    assert created.json()["active"] is True
    assert [state["code"] for state in created.json()["states"]].count("LISTO") == 1

    replay = await client.post(
        f"/admin/tenants/{result.tenant.id}/order-states",
        json=payload,
        headers={**ADMIN_HEADERS, "Idempotency-Key": key},
    )
    assert replay.status_code == 201
    assert replay.json()["version"] == 3

    stale = await client.post(
        f"/admin/tenants/{result.tenant.id}/order-states",
        json=payload,
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "STATE_CATALOG_VERSION_CONFLICT"

    invalid = await client.post(
        f"/admin/tenants/{result.tenant.id}/order-states",
        json={
            "base_version": 3,
            "states": [
                {
                    "code": "NUEVO",
                    "label": "Nuevo",
                    "action": "replace",
                    "replaces_code": "CREATED",
                }
            ],
        },
        headers={**ADMIN_HEADERS, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "STATE_REPLACEMENT_NOT_ALLOWED"

    not_found = await client.get(
        f"/admin/tenants/{uuid.uuid4()}/order-states", headers=ADMIN_HEADERS
    )
    assert not_found.status_code == 404
