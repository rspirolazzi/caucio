from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from admin_api.domain.licensing import LicenseAuditLog
from admin_api.domain.provisioning import ProvisioningAttempt
from admin_api.domain.tenant import Tenant, TenantChannel
from tests.contract.test_license_suspend import suspend
from tests.helpers import (
    ADMIN_HEADERS,
    active_tenant,
    intake_tenant,
    run_attempt,
    run_license_operation,
    tenant_payload,
)

CHANNELS = ["rappi", "pedidosya", "glovo", "uber_eats", "cabify", "mercado_libre"]


async def create(client, *, plan_code="starter", count=1, key=None):
    return await client.post(
        "/admin/tenants",
        headers={**ADMIN_HEADERS, "Idempotency-Key": key or str(uuid.uuid4())},
        json=tenant_payload(plan_code=plan_code, channels=CHANNELS[:count]),
    )


async def change(client, tenant, channel, action):
    url = f"/admin/tenants/{tenant.id}/channels/{channel}/source-config"
    if action == "save":
        return await client.put(url, headers=ADMIN_HEADERS, json={"hmac_secret": "new-secret"})
    return await client.post(f"{url}/{action}", headers=ADMIN_HEADERS)


async def assert_nothing_created(session, stack, enqueue_calls) -> None:
    for model in (Tenant, TenantChannel, ProvisioningAttempt, LicenseAuditLog):
        assert await session.scalar(select(func.count()).select_from(model)) == 0
    assert stack.state.licenses == {} and stack.state.secrets == {}
    assert enqueue_calls == []


def assert_exceeded(response, *, limit: int, requested: int) -> None:
    assert response.status_code == 409, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "PLAN_SOURCE_LIMIT_EXCEEDED"
    assert response.json()["errors"] == [
        {"limit": limit, "requested": requested, "excess": requested - limit}
    ]


# --- Intake


@pytest.mark.parametrize(("plan", "limit"), [("starter", 2), ("pro", 5)])
async def test_intake_at_the_limit(client, db_session, plan, limit) -> None:
    response = await create(client, plan_code=plan, count=limit)
    assert response.status_code == 201, response.text
    tenant = await db_session.get(Tenant, uuid.UUID(response.json()["tenant_id"]))
    assert tenant.max_sources == limit


@pytest.mark.parametrize(("plan", "limit"), [("starter", 2), ("pro", 5)])
async def test_intake_over_the_limit(
    client, db_session, fake_stack, enqueue_calls, plan, limit
) -> None:
    assert_exceeded(
        await create(client, plan_code=plan, count=limit + 1), limit=limit, requested=limit + 1
    )
    await assert_nothing_created(db_session, fake_stack, enqueue_calls)


@pytest.mark.parametrize(
    ("plan", "failures", "status", "code"),
    [
        ("gold", set(), 422, "PLAN_NOT_FOUND"),
        ("unlimited", set(), 503, "PLAN_LIMIT_MISSING"),
        ("starter", {"keygate_plan"}, 503, "LICENSE_SERVICE_UNAVAILABLE"),
    ],
)
async def test_intake_without_a_usable_plan(
    client, db_session, fake_stack, enqueue_calls, plan, failures, status, code
) -> None:
    fake_stack.state.plans["unlimited"] = None
    fake_stack.state.failures |= failures
    response = await create(client, plan_code=plan)
    assert (response.status_code, response.json()["code"]) == (status, code)
    await assert_nothing_created(db_session, fake_stack, enqueue_calls)


async def test_repeated_intake_does_not_ask_keygate(client, fake_stack) -> None:
    key = str(uuid.uuid4())
    first = await create(client, count=2, key=key)
    fake_stack.state.failures.add("keygate_plan")
    fake_stack.state.plans["starter"] = 1
    again = await create(client, count=2, key=key)
    assert (again.status_code, again.headers["Idempotent-Replayed"]) == (201, "true")
    assert again.json()["tenant_id"] == first.json()["tenant_id"]


async def test_a_limit_changed_in_keygate_applies_at_once(client, fake_stack) -> None:
    assert (await create(client, count=3)).status_code == 409
    fake_stack.state.plans["starter"] = 3
    assert (await create(client, count=3)).status_code == 201


# --- Channels


@pytest.fixture
async def tenant(db_session, client, fake_stack, settings, enqueue_calls):
    """At the limit of its plan, 2, with a third channel that is disabled."""
    fake_stack.state.plans["starter"] = 3
    tenant = await active_tenant(
        db_session, client, fake_stack, settings, channels=CHANNELS[:3]
    )
    assert (await change(client, tenant, "glovo", "disable")).status_code == 200
    fake_stack.state.plans["starter"] = 2
    enqueue_calls.clear()
    return tenant


async def channel_status(client, tenant, channel) -> str:
    response = await client.get(
        f"/admin/tenants/{tenant.id}/channels/{channel}/source-config", headers=ADMIN_HEADERS
    )
    return response.json()["status"]


@pytest.mark.parametrize("action", ["enable", "save"])
async def test_one_channel_too_many(client, tenant, fake_stack, enqueue_calls, action) -> None:
    secrets = dict(fake_stack.state.secrets)
    assert_exceeded(await change(client, tenant, "glovo", action), limit=2, requested=3)
    assert await channel_status(client, tenant, "glovo") == "disabled"
    assert fake_stack.state.secrets == secrets
    assert enqueue_calls == []


@pytest.mark.parametrize("action", ["enable", "save"])
async def test_disabling_one_leaves_room(client, tenant, action) -> None:
    assert (await change(client, tenant, "rappi", "disable")).status_code == 200
    assert (await change(client, tenant, "glovo", action)).status_code == 200
    assert_exceeded(await change(client, tenant, "rappi", action), limit=2, requested=3)


@pytest.mark.parametrize("action", ["enable", "save"])
async def test_an_enabled_channel_does_not_count_twice(
    client, tenant, fake_stack, action
) -> None:
    fake_stack.state.plans["starter"] = 1  # Already above: it keeps working.
    assert (await change(client, tenant, "rappi", action)).status_code == 200
    assert_exceeded(await change(client, tenant, "glovo", action), limit=1, requested=3)


async def test_a_channel_without_credentials_counts(
    client, db_session, fake_stack, settings
) -> None:
    result = await intake_tenant(db_session, stack=fake_stack, channels=CHANNELS[:2])
    await run_attempt(
        db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
    )
    assert (await change(client, result.tenant, "pedidosya", "disable")).status_code == 200
    fake_stack.state.plans["starter"] = 1
    assert_exceeded(await change(client, result.tenant, "pedidosya", "save"), limit=1, requested=2)


@pytest.mark.parametrize("action", ["enable", "save"])
async def test_the_last_known_limit_applies_without_keygate(
    client, tenant, fake_stack, db_session, action
) -> None:
    # The intake saved 3, which is the last limit that the platform read.
    fake_stack.state.failures.add("keygate_plan")
    assert (await change(client, tenant, "glovo", action)).status_code == 200

    # Reading the new limit replaces the saved one.
    fake_stack.state.failures.clear()
    assert (await change(client, tenant, "rappi", "disable")).status_code == 200
    assert (await change(client, tenant, "glovo", "disable")).status_code == 200
    assert (await change(client, tenant, "glovo", action)).status_code == 200
    await db_session.refresh(tenant)
    assert tenant.max_sources == 2
    fake_stack.state.failures.add("keygate_plan")
    assert_exceeded(await change(client, tenant, "rappi", action), limit=2, requested=3)


async def test_without_keygate_nor_a_known_limit(
    client, tenant, fake_stack, db_session
) -> None:
    tenant.max_sources = None  # Created before the limits existed.
    await db_session.commit()
    fake_stack.state.failures.add("keygate_plan")
    response = await change(client, tenant, "glovo", "enable")
    assert (response.status_code, response.json()["code"]) == (503, "LICENSE_SERVICE_UNAVAILABLE")


async def test_a_plan_that_lost_its_limit(client, tenant, fake_stack) -> None:
    fake_stack.state.plans["starter"] = None
    response = await change(client, tenant, "glovo", "enable")
    assert (response.status_code, response.json()["code"]) == (503, "PLAN_LIMIT_MISSING")


async def test_the_limit_also_applies_while_suspended(
    client, tenant, fake_stack, engine
) -> None:
    operation = (await suspend(client, tenant.id)).json()
    await run_license_operation(engine, operation["operation_id"], fake_stack)
    assert_exceeded(await change(client, tenant, "glovo", "enable"), limit=2, requested=3)


async def test_license_shows_the_use_of_the_limit(client, tenant, fake_stack) -> None:
    async def usage():
        body = (
            await client.get(f"/admin/tenants/{tenant.id}/license", headers=ADMIN_HEADERS)
        ).json()
        return body["max_sources"], body["enabled_sources"]

    assert await usage() == (2, 2)
    fake_stack.state.plans["starter"] = 1
    assert await usage() == (1, 2)
    fake_stack.state.plans["starter"] = None
    assert await usage() == (None, 2)
    fake_stack.state.failures.add("keygate_read")
    assert await usage() == (3, 2)
