from __future__ import annotations

import copy

import pytest

from admin_api.domain.tenant import TenantStatus
from tests.contract.test_license_suspend import assert_schema, audit, set_status
from tests.helpers import ADMIN_HEADERS, active_tenant


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings):
    return await active_tenant(db_session, client, fake_stack, settings)


@pytest.mark.parametrize(
    ("tenant_status", "in_keygate", "expected"),
    [
        ("active", {"status": "active"}, []),
        ("active", {"status": "suspended"}, ["license_status"]),
        ("active", {"status": "revoked"}, ["license_status"]),
        ("active", {"status": "expired"}, ["license_status"]),
        ("active", {"plan_code": "pro"}, ["license_plan"]),
        ("active", {"status": "suspended", "plan_code": "pro"}, ["license_status", "license_plan"]),
        ("active", None, ["license_missing"]),
        ("suspended", {"status": "suspended"}, []),
        ("suspended", {"status": "active"}, ["license_status"]),
        ("suspended", {"status": "revoked"}, ["license_status"]),
        # The operation is changing the status, but not the plan.
        ("suspending", {"status": "active"}, []),
        ("suspending", {"status": "suspended"}, []),
        ("reactivating", {"status": "suspended"}, []),
        ("reactivating", {"status": "active", "plan_code": "pro"}, ["license_plan"]),
        ("suspending", None, ["license_missing"]),
        # Its license may not exist yet, or was revoked.
        ("provisioning", None, []),
        ("provisioning_failed", {"status": "revoked"}, []),
    ],
)
async def test_differences_are_shown_and_not_corrected(
    client, tenant, db_session, fake_stack, tenant_status, in_keygate, expected
) -> None:
    licenses = fake_stack.state.licenses
    if in_keygate is None:
        licenses.clear()
    else:
        next(iter(licenses.values())).update(in_keygate)
    await set_status(db_session, tenant, TenantStatus(tenant_status))
    before = copy.deepcopy(licenses)
    for _ in range(2):
        response = await client.get(f"/admin/tenants/{tenant.id}/license", headers=ADMIN_HEADERS)
        assert response.status_code == 200, response.text
        assert_schema("License", response.json())
        assert response.json()["mismatches"] == expected
    assert licenses == before
    await db_session.refresh(tenant)
    assert (tenant.status.value, tenant.plan_code) == (tenant_status, "starter")
    assert await audit(db_session, tenant.id) == []


@pytest.mark.parametrize("status", ["active", "suspended", "suspending"])
async def test_without_keygate_nothing_is_compared(
    client, tenant, db_session, fake_stack, status
) -> None:
    next(iter(fake_stack.state.licenses.values())).update(status="revoked", plan_code="pro")
    fake_stack.state.failures.add("keygate_read")
    await set_status(db_session, tenant, TenantStatus(status))
    response = await client.get(f"/admin/tenants/{tenant.id}/license", headers=ADMIN_HEADERS)
    body = response.json()
    assert response.status_code == 200
    assert (body["license"]["status"], body["license"]["plan_code"]) == ("unavailable", None)
    assert (body["mismatches"], body["plan_code"], body["max_sources"]) == ([], "starter", 2)
