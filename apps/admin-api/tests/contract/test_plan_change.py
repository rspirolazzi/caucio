from __future__ import annotations

import uuid

import pytest

from admin_api.api.deps import get_operator
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.operators import OperatorRole
from admin_api.main import app
from tests.contract.test_license_suspend import assert_schema, audit, set_status, suspend
from tests.contract.test_plan_limits import CHANNELS, assert_exceeded, change, channel_status
from tests.helpers import ADMIN_HEADERS, active_tenant, run_license_operation


async def change_plan(client, tenant_id, plan_code, **seen):
    return await client.put(
        f"/admin/tenants/{tenant_id}/plan",
        headers=ADMIN_HEADERS,
        json={"plan_code": plan_code, **seen},
    )


def license_of(stack) -> dict:
    [found] = stack.state.licenses.values()
    return found


async def assert_unchanged(session, stack, tenant, plan) -> None:
    await session.refresh(tenant)
    assert tenant.plan_code == plan
    assert license_of(stack)["plan_code"] == plan


async def assert_last_entry(session, tenant, outcome, **details) -> None:
    entry = (await audit(session, tenant.id))[-1]
    assert (entry.action.value, entry.outcome.value, entry.actor) == (
        "change_plan", outcome, "dev-operator",
    )
    assert entry.details == details


@pytest.fixture
async def make_tenant(db_session, client, fake_stack, settings, enqueue_calls):
    async def make(plan, count):
        tenant = await active_tenant(
            db_session, client, fake_stack, settings, plan_code=plan, channels=CHANNELS[:count]
        )
        enqueue_calls.clear()
        return tenant

    return make


async def test_upgrade_makes_room_at_once(
    client, make_tenant, db_session, fake_stack, enqueue_calls
) -> None:
    fake_stack.state.plans["starter"] = 3
    tenant = await make_tenant("starter", 3)
    assert (await change(client, tenant, "glovo", "disable")).status_code == 200
    fake_stack.state.plans["starter"] = 2
    enqueue_calls.clear()
    assert_exceeded(await change(client, tenant, "glovo", "enable"), limit=2, requested=3)

    response = await change_plan(client, tenant.id, "pro")
    assert response.status_code == 200, response.text
    body = response.json()
    assert_schema("License", body)
    assert (body["plan_code"], body["max_sources"], body["enabled_sources"]) == ("pro", 5, 2)
    assert (body["tenant_status"], body["mismatches"]) == ("active", [])
    assert enqueue_calls == []  # Nothing that receives orders was touched.
    await db_session.refresh(tenant)
    assert tenant.max_sources == 5
    assert license_of(fake_stack)["plan_code"] == "pro"
    await assert_last_entry(db_session, tenant, "succeeded", from_plan="starter", to_plan="pro")
    assert (await change(client, tenant, "glovo", "enable")).status_code == 200


async def test_downgrade_that_fits(client, make_tenant, db_session, fake_stack) -> None:
    tenant = await make_tenant("pro", 2)
    response = await change_plan(client, tenant.id, "starter")
    assert response.status_code == 200, response.text
    assert (response.json()["plan_code"], response.json()["max_sources"]) == ("starter", 2)
    await assert_last_entry(db_session, tenant, "succeeded", from_plan="pro", to_plan="starter")


async def test_downgrade_with_too_many_channels(
    client, make_tenant, db_session, fake_stack
) -> None:
    tenant = await make_tenant("pro", 4)
    assert_exceeded(await change_plan(client, tenant.id, "starter"), limit=2, requested=4)
    await assert_unchanged(db_session, fake_stack, tenant, "pro")
    assert tenant.max_sources == 5
    for channel in CHANNELS[:4]:
        assert await channel_status(client, tenant, channel) == "configured"
    await assert_last_entry(
        db_session, tenant, "rejected",
        from_plan="pro", to_plan="starter", excess_sources=2,
        error_code="PLAN_SOURCE_LIMIT_EXCEEDED",
    )

    # Once the operator disables them, the same request is accepted.
    for channel in CHANNELS[2:4]:
        assert (await change(client, tenant, channel, "disable")).status_code == 200
    assert (await change_plan(client, tenant.id, "starter")).status_code == 200


async def test_same_plan_has_no_effect(client, make_tenant, db_session, fake_stack) -> None:
    tenant = await make_tenant("starter", 2)
    fake_stack.state.plans["starter"] = 1  # Being above the limit is not a problem either.
    fake_stack.state.failures.add("keygate_change_plan")
    response = await change_plan(client, tenant.id, "starter")
    assert response.status_code == 200, response.text
    assert response.json()["plan_code"] == "starter"
    assert await audit(db_session, tenant.id) == []


async def test_a_plan_that_somebody_else_changed(
    client, make_tenant, db_session, fake_stack
) -> None:
    tenant = await make_tenant("pro", 1)
    fake_stack.state.plans["max"] = 9
    response = await change_plan(client, tenant.id, "max", expected_plan_code="starter")
    assert (response.status_code, response.json()["code"]) == (409, "STALE_DATA")
    assert_schema("Problem", response.json())
    await assert_unchanged(db_session, fake_stack, tenant, "pro")
    assert tenant.max_sources == 5
    await assert_last_entry(
        db_session, tenant, "rejected", from_plan="pro", to_plan="max", error_code="STALE_DATA"
    )
    # A repeated request, after an answer that was lost, still has the plan of before.
    assert (await change_plan(client, tenant.id, "pro", expected_plan_code="starter")).is_success
    assert (await change_plan(client, tenant.id, "max", expected_plan_code="pro")).is_success
    await assert_unchanged(db_session, fake_stack, tenant, "max")


@pytest.mark.parametrize(("saved", "in_keygate"), [("starter", "pro"), ("pro", "starter")])
async def test_repeating_it_corrects_a_difference(
    client, make_tenant, db_session, fake_stack, saved, in_keygate
) -> None:
    tenant = await make_tenant(saved, 1)
    license_of(fake_stack)["plan_code"] = in_keygate
    response = await change_plan(client, tenant.id, "pro")
    assert response.status_code == 200, response.text
    assert response.json()["mismatches"] == []
    await assert_unchanged(db_session, fake_stack, tenant, "pro")
    await assert_last_entry(db_session, tenant, "succeeded", from_plan=saved, to_plan="pro")


async def test_a_suspended_tenant_stays_suspended(
    client, make_tenant, db_session, fake_stack, engine
) -> None:
    tenant = await make_tenant("starter", 1)
    operation = (await suspend(client, tenant.id)).json()
    await run_license_operation(engine, operation["operation_id"], fake_stack)
    response = await change_plan(client, tenant.id, "pro")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["tenant_status"], body["license"]["status"]) == ("suspended", "suspended")
    assert (body["plan_code"], body["mismatches"]) == ("pro", [])


@pytest.mark.parametrize(
    ("status", "operation", "code"),
    [
        ("provisioning", None, "INVALID_TENANT_STATUS"),
        ("provisioning_failed", None, "INVALID_TENANT_STATUS"),
        ("suspending", "running", "LICENSE_OPERATION_IN_PROGRESS"),
        ("suspending", "incomplete", "LICENSE_OPERATION_INCOMPLETE"),
        ("reactivating", "queued", "LICENSE_OPERATION_IN_PROGRESS"),
    ],
)
async def test_rejected_by_the_status(
    client, make_tenant, db_session, fake_stack, status, operation, code
) -> None:
    tenant = await make_tenant("starter", 1)
    action = "reactivate" if status == "reactivating" else "suspend"
    await set_status(db_session, tenant, status, operation, action)
    response = await change_plan(client, tenant.id, "pro")
    assert (response.status_code, response.json()["code"]) == (409, code)
    assert_schema("Problem", response.json())
    await assert_unchanged(db_session, fake_stack, tenant, "starter")
    await assert_last_entry(
        db_session, tenant, "rejected", from_plan="starter", to_plan="pro", error_code=code
    )


@pytest.mark.parametrize(
    ("plan", "status", "code", "outcome"),
    [
        ("gold", 422, "PLAN_NOT_FOUND", "rejected"),
        ("unlimited", 503, "PLAN_LIMIT_MISSING", "failed"),
    ],
)
async def test_without_a_usable_plan(
    client, make_tenant, db_session, fake_stack, plan, status, code, outcome
) -> None:
    tenant = await make_tenant("starter", 1)
    fake_stack.state.plans["unlimited"] = None
    response = await change_plan(client, tenant.id, plan)
    assert (response.status_code, response.json()["code"]) == (status, code)
    await assert_unchanged(db_session, fake_stack, tenant, "starter")
    await assert_last_entry(
        db_session, tenant, outcome, from_plan="starter", to_plan=plan, error_code=code
    )


@pytest.mark.parametrize("failure", ["keygate_read", "keygate_plan", "keygate_change_plan"])
async def test_nothing_changes_without_keygate(
    client, make_tenant, db_session, fake_stack, failure
) -> None:
    tenant = await make_tenant("starter", 1)
    fake_stack.state.failures.add(failure)
    response = await change_plan(client, tenant.id, "pro")
    assert (response.status_code, response.json()["code"]) == (503, "LICENSE_SERVICE_UNAVAILABLE")
    await assert_unchanged(db_session, fake_stack, tenant, "starter")
    assert tenant.max_sources == 2
    await assert_last_entry(
        db_session, tenant, "failed",
        from_plan="starter", to_plan="pro", error_code="LICENSE_SERVICE_UNAVAILABLE",
    )
    fake_stack.state.failures.clear()
    assert (await change_plan(client, tenant.id, "pro")).status_code == 200


@pytest.mark.parametrize("plan", ["starter", "pro"])
@pytest.mark.parametrize("code", ["LICENSE_REVOKED", "LICENSE_MISSING"])
async def test_without_a_license_to_change(
    client, make_tenant, db_session, fake_stack, plan, code
) -> None:
    tenant = await make_tenant("starter", 1)
    if code == "LICENSE_REVOKED":
        license_of(fake_stack)["status"] = "revoked"
    else:
        fake_stack.state.licenses.clear()
    response = await change_plan(client, tenant.id, plan)
    assert (response.status_code, response.json()["code"]) == (409, code)
    await db_session.refresh(tenant)
    assert tenant.plan_code == "starter"
    await assert_last_entry(
        db_session, tenant, "rejected", from_plan="starter", to_plan=plan, error_code=code
    )


@pytest.mark.parametrize(
    "body", [{}, {"plan_code": ""}, {"plan_code": "x" * 65}, {"plan_code": "pro", "force": True},
             {"plan_code": "pro", "expected_plan_code": ""}]
)
async def test_invalid_body(client, body) -> None:
    response = await client.put(
        f"/admin/tenants/{uuid.uuid4()}/plan", headers=ADMIN_HEADERS, json=body
    )
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")


async def test_unknown_tenant(client) -> None:
    response = await change_plan(client, uuid.uuid4(), "pro")
    assert (response.status_code, response.json()["code"]) == (404, "TENANT_NOT_FOUND")


async def test_only_a_platform_admin(client, make_tenant, db_session, fake_stack) -> None:
    tenant = await make_tenant("starter", 1)
    app.dependency_overrides[get_operator] = lambda: OperatorPrincipal("viewer", OperatorRole.READ)
    try:
        response = await change_plan(client, tenant.id, "pro")
    finally:
        del app.dependency_overrides[get_operator]
    assert response.status_code == 403
    await assert_unchanged(db_session, fake_stack, tenant, "starter")
