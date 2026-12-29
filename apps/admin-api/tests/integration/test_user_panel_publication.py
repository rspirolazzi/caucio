"""When the route of a tenant to the merchant application exists."""

from __future__ import annotations

import pytest

from admin_api.domain.tenant import TenantStatus
from admin_api.integrations.fakes import build_fake_stack
from admin_api.services.ingestion.reconciliation import reconcile_active_tenants
from admin_api.services.provisioning.orchestrator import ProvisioningFailed
from admin_api.services.provisioning.rollback import cleanup_attempt
from tests.helpers import (
    ADMIN_HEADERS,
    active_tenant,
    intake_tenant,
    run_attempt,
    run_license_operation,
)


def route(tenant) -> dict[str, str]:
    return {tenant.slug: f"http://medusa-backend-{tenant.slug}:9000"}


async def test_a_new_tenant_is_published(db_session, fake_stack, settings) -> None:
    settings = settings.model_copy(
        update={"user_panel_host": "app.localhost", "user_panel_base_url": "http://app.localhost/"}
    )
    result = await intake_tenant(db_session)
    await run_attempt(
        db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
    )
    assert fake_stack.state.user_panel_routes == route(result.tenant)
    (container,) = fake_stack.state.containers.values()
    assert container.environment["USER_PANEL_BASE_URL"] == "http://app.localhost"


async def test_undoing_a_tenant_deletes_it(db_session, settings) -> None:
    stack = build_fake_stack("health_check")
    result = await intake_tenant(db_session)
    with pytest.raises(ProvisioningFailed):
        await run_attempt(db_session, attempt_id=result.attempt.id, stack=stack, settings=settings)
    assert stack.state.user_panel_routes == route(result.tenant)
    stack.traefik.failure_step = "user_panel_delete"
    assert await cleanup_attempt(db_session, attempt_id=result.attempt.id, stack=stack) is False
    stack.traefik.failure_step = ""
    assert await cleanup_attempt(db_session, attempt_id=result.attempt.id, stack=stack) is True
    assert stack.state.user_panel_routes == {}


async def test_a_suspension_keeps_it_and_the_hourly_check_restores_it(
    client, db_session, engine, fake_stack, settings
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    state = fake_stack.state

    async def hourly() -> None:
        # As if the tenant were older than the application.
        state.user_panel_routes.clear()
        await reconcile_active_tenants(db_session, stack=fake_stack, settings=settings)
        assert state.user_panel_routes == route(tenant)

    await hourly()
    accepted = await client.post(
        f"/admin/tenants/{tenant.id}/suspend", headers=ADMIN_HEADERS, json={"reason": "Impago"}
    )
    await run_license_operation(engine, accepted.json()["operation_id"], fake_stack)
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.SUSPENDED
    assert state.user_panel_routes == route(tenant) and state.tracking_routes == {}
    await hourly()
    assert state.tracking_routes == {} and state.traefik_routes == {}
