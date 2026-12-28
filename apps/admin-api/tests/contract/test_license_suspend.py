from __future__ import annotations

import uuid

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import select

from admin_api.api.deps import get_operator
from admin_api.api.v1 import admin_licenses
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.licensing import (
    LicenseAction,
    LicenseAuditAction,
    LicenseAuditLog,
    LicenseOperation,
    LicenseOperationStatus,
)
from admin_api.domain.operators import OperatorRole
from admin_api.domain.tenant import TenantStatus
from admin_api.main import app
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant, run_license_operation
from tests.node_helpers import ROOT

CONTRACT = yaml.safe_load(
    (ROOT / "specs/005-license-suspension/contracts/license-admin.openapi.yaml").read_text("utf-8")
)
REASON = {"reason": "Factura impaga"}


def _json_schema(node):
    """OpenAPI 3.0 writes a nullable value in its own way."""
    if isinstance(node, list):
        return [_json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    result = {key: _json_schema(value) for key, value in node.items() if key != "nullable"}
    return {"anyOf": [result, {"type": "null"}]} if node.get("nullable") is True else result


def assert_schema(name: str, payload: dict) -> None:
    Draft202012Validator(
        {"$ref": f"#/components/schemas/{name}", "components": _json_schema(CONTRACT["components"])},
        format_checker=FormatChecker(),
    ).validate(payload)


async def suspend(client, tenant_id, body=REASON):
    return await client.post(
        f"/admin/tenants/{tenant_id}/suspend", headers=ADMIN_HEADERS, json=body
    )


async def audit(session, tenant_id, *, issuing: bool = False) -> list[LicenseAuditLog]:
    """Entries of the operations. With `issuing`, also those of the provisioning."""
    result = await session.execute(
        select(LicenseAuditLog)
        .where(LicenseAuditLog.tenant_id == tenant_id)
        .order_by(LicenseAuditLog.occurred_at)
    )
    provisioning = {LicenseAuditAction.ISSUE, LicenseAuditAction.REVOKE}
    return [entry for entry in result.scalars() if issuing or entry.action not in provisioning]


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings):
    return await active_tenant(db_session, client, fake_stack, settings)


async def set_status(session, tenant, status, operation_status=None, action="suspend") -> None:
    tenant.status = status
    if operation_status is not None:
        session.add(LicenseOperation(
            tenant_id=tenant.id, action=LicenseAction(action), status=operation_status,
            reason="previous", requested_by="another", last_requested_by="another",
        ))
    await session.commit()


async def test_accepted_with_its_location(client, tenant, enqueue_calls, db_session) -> None:
    response = await suspend(client, tenant.id)
    assert response.status_code == 202, response.text
    body = response.json()
    assert_schema("Operation", body)
    assert (body["status"], body["reason"]) == ("queued", "Factura impaga")
    assert [step["step_key"] for step in body["steps"]] == [
        "keygate_license", "ingress_routes", "convoy_endpoints", "n8n_workflows", "medusa_access",
    ]
    assert enqueue_calls[-1] == ("license", body["operation_id"])
    location = response.headers["Location"]
    assert location.endswith(f"/license-operations/{body['operation_id']}")
    found = await client.get(location, headers=ADMIN_HEADERS)
    # SQLite does not keep the time zone.
    assert found.status_code == 200
    assert {**found.json(), "created_at": body["created_at"]} == body
    [entry] = await audit(db_session, tenant.id)
    assert (entry.outcome.value, entry.actor, entry.reason) == (
        "requested", "dev-operator", "Factura impaga",
    )

    # A repeated request joins the one in progress.
    again = await suspend(client, tenant.id, {"reason": "Otro motivo"})
    assert again.status_code == 202
    assert again.json()["operation_id"] == body["operation_id"]
    assert again.json()["reason"] == "Factura impaga"
    assert len(await audit(db_session, tenant.id)) == 1


@pytest.mark.parametrize(
    "body", [{}, {"reason": None}, {"reason": "  a "}, {"reason": "x" * 501},
             {**REASON, "force": True}],
)
async def test_the_reason_is_mandatory(client, tenant, db_session, body) -> None:
    response = await suspend(client, tenant.id, body)
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_ERROR"
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.ACTIVE
    assert await audit(db_session, tenant.id) == []


async def test_already_suspended_has_no_effect(
    client, tenant, db_session, engine, fake_stack, enqueue_calls
) -> None:
    operation = (await suspend(client, tenant.id)).json()
    await run_license_operation(engine, operation["operation_id"], fake_stack)
    before = len(await audit(db_session, tenant.id))
    enqueue_calls.clear()
    response = await suspend(client, tenant.id)
    assert response.status_code == 200
    body = response.json()
    assert_schema("License", body)
    assert (body["tenant_status"], body["license"]["status"]) == ("suspended", "suspended")
    assert body["mismatches"] == [] and body["current_operation"] is None
    assert enqueue_calls == [] and len(await audit(db_session, tenant.id)) == before


@pytest.mark.parametrize(
    ("status", "operation", "action", "code"),
    [
        ("provisioning", None, None, "INVALID_TENANT_STATUS"),
        ("provisioning_failed", None, None, "INVALID_TENANT_STATUS"),
        ("suspending", "incomplete", "suspend", "LICENSE_OPERATION_INCOMPLETE"),
        ("reactivating", "running", "reactivate", "LICENSE_OPERATION_IN_PROGRESS"),
        ("reactivating", "incomplete", "reactivate", "LICENSE_OPERATION_INCOMPLETE"),
    ],
)
async def test_rejections_are_audited(
    client, db_session, enqueue_calls, status, operation, action, code
) -> None:
    tenant = (await intake_tenant(db_session)).tenant
    await set_status(
        db_session, tenant, TenantStatus(status),
        LicenseOperationStatus(operation) if operation else None, action or "suspend",
    )
    response = await suspend(client, tenant.id)
    assert response.status_code == 409
    assert_schema("Problem", response.json())
    assert response.json()["code"] == code
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus(status) and enqueue_calls == []
    [entry] = await audit(db_session, tenant.id)
    assert (entry.outcome.value, entry.reason) == ("rejected", "Factura impaga")
    assert entry.details == {"error_code": code}


async def test_a_reader_cannot_suspend(client, tenant) -> None:
    urls = [f"/admin/tenants/{tenant.id}/license",
            f"/admin/tenants/{tenant.id}/license-operations/{uuid.uuid4()}"]
    assert (await client.post(f"/admin/tenants/{tenant.id}/suspend", json=REASON)).status_code == 401
    app.dependency_overrides[get_operator] = lambda: OperatorPrincipal("support", OperatorRole.READ)
    assert (await suspend(client, tenant.id)).status_code == 403
    responses = [await client.get(url, headers=ADMIN_HEADERS) for url in urls]
    assert [response.status_code for response in responses] == [200, 404]


async def test_unknown_tenant_or_operation(client, tenant, db_session) -> None:
    missing = uuid.uuid4()
    for response in (
        await suspend(client, missing),
        await client.get(f"/admin/tenants/{missing}/license", headers=ADMIN_HEADERS),
    ):
        assert (response.status_code, response.json()["code"]) == (404, "TENANT_NOT_FOUND")
    operation = (await suspend(client, tenant.id)).json()["operation_id"]
    # The operation of another tenant is not visible.
    other = (await intake_tenant(db_session, name="Otro")).tenant
    response = await client.get(
        f"/admin/tenants/{other.id}/license-operations/{operation}", headers=ADMIN_HEADERS
    )
    assert response.json()["code"] == "LICENSE_OPERATION_NOT_FOUND"


async def test_the_queue_is_down(client, tenant, enqueue_calls, monkeypatch) -> None:
    def fail(_operation_id) -> None:
        raise ConnectionError

    with monkeypatch.context() as patch:
        patch.setattr(admin_licenses, "enqueue_license_operation", fail)
        assert (await suspend(client, tenant.id)).status_code == 503
    # Repeating it sends the operation that was already accepted.
    response = await suspend(client, tenant.id)
    assert response.status_code == 202
    assert enqueue_calls[-1] == ("license", response.json()["operation_id"])


async def test_license_reading(client, tenant, fake_stack) -> None:
    url = f"/admin/tenants/{tenant.id}/license"
    response = await client.get(url, headers=ADMIN_HEADERS)
    body = response.json()
    assert_schema("License", body)
    assert (body["plan_code"], body["max_sources"], body["enabled_sources"]) == ("starter", 2, 1)
    assert body["license"]["status"] == "active" and body["mismatches"] == []
    keys = [item["license_key"] for item in fake_stack.state.licenses.values()]
    assert keys and not any(key in response.text for key in keys)

    await client.post(
        f"/admin/tenants/{tenant.id}/channels/rappi/source-config/disable", headers=ADMIN_HEADERS
    )
    fake_stack.state.failures.add("keygate_read")
    response = await client.get(url, headers=ADMIN_HEADERS)
    body = response.json()
    assert response.status_code == 200
    assert_schema("License", body)
    assert body["license"]["status"] == "unavailable" and body["mismatches"] == []
    assert body["enabled_sources"] == 0
