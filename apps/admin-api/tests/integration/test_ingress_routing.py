from __future__ import annotations

import pytest

from admin_api.domain.tenant import TenantStatus
from tests.helpers import intake_tenant, run_attempt, sync_ingress_routes


@pytest.mark.asyncio
async def test_pending_and_unselected_channels_have_no_route(
    db_session, settings, fake_stack, client
) -> None:
    result = await intake_tenant(db_session, channels=["rappi"])
    await run_attempt(
        db_session,
        attempt_id=result.attempt.id,
        stack=fake_stack,
        settings=settings,
    )
    tenant_id = str(result.tenant.id)
    assert fake_stack.state.traefik_routes == {}
    response = await client.get(
        f"/admin/tenants/{tenant_id}/channels/rappi/source-config",
        headers={"Authorization": "Bearer test-token"},
    )
    assert response.json()["status"] == "pending_credentials"
    unselected = await client.get(
        f"/admin/tenants/{tenant_id}/channels/cabify/source-config",
        headers={"Authorization": "Bearer test-token"},
    )
    assert unselected.status_code == 404


@pytest.mark.asyncio
async def test_configured_route_is_withdrawn_on_disable_and_suspension(
    db_session, session_factory, settings, fake_stack, client
) -> None:
    result = await intake_tenant(db_session, channels=["rappi", "pedidosya"])
    await run_attempt(
        db_session,
        attempt_id=result.attempt.id,
        stack=fake_stack,
        settings=settings,
    )
    tenant_id = str(result.tenant.id)
    headers = {"Authorization": "Bearer test-token"}
    for channel in ("rappi", "pedidosya"):
        response = await client.put(
            f"/admin/tenants/{tenant_id}/channels/{channel}/source-config",
            headers=headers,
            json={"hmac_secret": f"{channel}-secret"},
        )
        assert response.status_code == 200
    await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
    assert len(fake_stack.state.traefik_routes) == 2

    await client.post(
        f"/admin/tenants/{tenant_id}/channels/rappi/source-config/disable",
        headers=headers,
    )
    await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
    assert "webhook-cliente-demo-rappi" not in fake_stack.state.traefik_routes
    assert "webhook-cliente-demo-pedidosya" in fake_stack.state.traefik_routes

    tenant = result.tenant
    await db_session.refresh(tenant)
    tenant.status = TenantStatus.SUSPENDED
    await db_session.commit()
    await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
    assert fake_stack.state.traefik_routes == {}

    tenant.status = TenantStatus.ACTIVE
    await db_session.commit()
    await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
    assert set(fake_stack.state.traefik_routes) == {
        "webhook-cliente-demo-pedidosya",
    }
