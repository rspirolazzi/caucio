from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from admin_api.api.deps import get_operator
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.licensing import LicenseAuditLog, LicenseOperation, LicenseOperationStatus
from admin_api.domain.operators import OperatorRole
from admin_api.domain.tenant import TenantStatus
from admin_api.main import app
from tests.contract.test_license_suspend import assert_schema, audit, set_status, suspend
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant, run_license_operation


async def reactivate(client, tenant_id, **request):
    return await client.post(
        f"/admin/tenants/{tenant_id}/reactivate", headers=ADMIN_HEADERS, **request
    )


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings, engine, enqueue_calls):
    """Suspended, with everything cut."""
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    operation = (await suspend(client, tenant.id)).json()
    status = await run_license_operation(engine, operation["operation_id"], fake_stack)
    assert status == LicenseOperationStatus.SUCCEEDED
    enqueue_calls.clear()
    await db_session.refresh(tenant)
    return tenant


async def test_accepted_with_its_location(client, tenant, enqueue_calls, db_session) -> None:
    response = await reactivate(client, tenant.id, json={"reason": "Pagó la factura"})
    assert response.status_code == 202, response.text
    body = response.json()
    assert_schema("Operation", body)
    assert (body["action"], body["status"], body["reason"]) == (
        "reactivate", "queued", "Pagó la factura",
    )
    assert [step["step_key"] for step in body["steps"]] == [
        "medusa_access", "n8n_workflows", "convoy_endpoints", "ingress_routes", "keygate_license",
        "health_check",
    ]
    assert enqueue_calls == [("license", body["operation_id"])]
    assert response.headers["Location"].endswith(f"/license-operations/{body['operation_id']}")
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.REACTIVATING
    entry = (await audit(db_session, tenant.id))[-1]
    assert (entry.action.value, entry.outcome.value, entry.actor, entry.reason) == (
        "reactivate", "requested", "dev-operator", "Pagó la factura",
    )

    # A repeated request joins the one in progress. A suspension has to wait.
    again = await reactivate(client, tenant.id)
    assert (again.status_code, again.json()["operation_id"]) == (202, body["operation_id"])
    other = await suspend(client, tenant.id)
    assert (other.status_code, other.json()["code"]) == (409, "LICENSE_OPERATION_IN_PROGRESS")


@pytest.mark.parametrize("request_body", [{}, {"json": {}}, {"json": {"reason": None}}])
async def test_the_reason_is_optional(client, tenant, request_body) -> None:
    response = await reactivate(client, tenant.id, **request_body)
    assert response.status_code == 202 and response.json()["reason"] is None


@pytest.mark.parametrize("body", [{"reason": " a "}, {"reason": "x" * 501}, {"force": True}])
async def test_invalid_body(client, tenant, body) -> None:
    response = await reactivate(client, tenant.id, json=body)
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")


async def test_already_active_has_no_effect(
    client, db_session, fake_stack, settings, enqueue_calls
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    enqueue_calls.clear()
    response = await reactivate(client, tenant.id)
    assert response.status_code == 200
    assert_schema("License", response.json())
    assert response.json()["tenant_status"] == "active"
    assert enqueue_calls == [] and await audit(db_session, tenant.id) == []


async def test_a_revoked_license_is_rejected(
    client, tenant, db_session, fake_stack, enqueue_calls
) -> None:
    [license_data] = fake_stack.state.licenses.values()
    license_data["status"] = "revoked"
    response = await reactivate(client, tenant.id, json={"reason": "Pagó"})
    assert (response.status_code, response.json()["code"]) == (409, "LICENSE_REVOKED")
    assert_schema("Problem", response.json())
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.SUSPENDED and enqueue_calls == []
    entry = (await audit(db_session, tenant.id))[-1]
    assert (entry.action.value, entry.outcome.value) == ("reactivate", "rejected")
    assert entry.details == {"error_code": "LICENSE_REVOKED"}


async def test_accepted_if_keygate_does_not_answer(client, tenant, fake_stack) -> None:
    fake_stack.state.failures.add("keygate_read")
    assert (await reactivate(client, tenant.id)).status_code == 202


@pytest.mark.parametrize(
    ("status", "operation", "action", "code"),
    [
        ("provisioning", None, None, "INVALID_TENANT_STATUS"),
        ("provisioning_failed", None, None, "INVALID_TENANT_STATUS"),
        ("suspending", "running", "suspend", "LICENSE_OPERATION_IN_PROGRESS"),
        ("suspending", "incomplete", "suspend", "LICENSE_OPERATION_INCOMPLETE"),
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
    before = len((await db_session.scalars(select(LicenseOperation))).all())
    response = await reactivate(client, tenant.id)
    assert (response.status_code, response.json()["code"]) == (409, code)
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus(status) and enqueue_calls == []
    assert len((await db_session.scalars(select(LicenseOperation))).all()) == before
    [entry] = await db_session.scalars(select(LicenseAuditLog))
    assert (entry.outcome.value, entry.details) == ("rejected", {"error_code": code})


async def test_only_a_platform_admin_and_a_known_tenant(client, tenant) -> None:
    missing = await reactivate(client, uuid.uuid4())
    assert (missing.status_code, missing.json()["code"]) == (404, "TENANT_NOT_FOUND")
    url = f"/admin/tenants/{tenant.id}/reactivate"
    assert (await client.post(url)).status_code == 401
    app.dependency_overrides[get_operator] = lambda: OperatorPrincipal("support", OperatorRole.READ)
    assert (await reactivate(client, tenant.id)).status_code == 403
