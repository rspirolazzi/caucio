from __future__ import annotations

import pytest

from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import SourceConfigStatus
from admin_api.domain.tenant import TenantStatus
from admin_api.services.ingestion.channel_profiles import PEDIDOSYA_FORMAT, RAPPI_FORMAT
from admin_api.services.ingestion.source_config import get_source_config
from tests.helpers import (
    ADMIN_HEADERS,
    active_tenant,
    intake_tenant,
    run_attempt,
    run_license_operation,
    sync_ingress_routes,
)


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


@pytest.mark.parametrize("synchronized", [False, True])
async def test_a_connected_rappi_keeps_its_route_while_it_receives_nothing(
    db_session, engine, session_factory, settings, fake_stack, client, synchronized
) -> None:
    """Rappi keeps asking if the store is available, and channel-gateway has to say no."""
    tenant = await active_tenant(
        db_session, client, fake_stack, settings, channels=["rappi", "pedidosya"]
    )
    formats = {Channel.RAPPI: RAPPI_FORMAT, Channel.PEDIDOSYA: PEDIDOSYA_FORMAT}
    for channel, version in formats.items():
        config = await get_source_config(db_session, tenant.id, channel)
        config.verifier_profile_version = version
    await db_session.commit()
    routes = fake_stack.state.traefik_routes
    both = {f"webhook-{tenant.slug}-{channel.value}" for channel in formats}
    rappi = f"webhook-{tenant.slug}-rappi"

    async def sync() -> None:
        await sync_ingress_routes(session_factory, tenant.id, fake_stack)

    await sync()
    assert set(routes) == both
    assert routes[rappi]["events"] == [
        "new-order", "order-event-cancel", "order-other-event", "ping",
    ]

    for path, expected in (("suspend", {rappi}), ("reactivate", both)):
        response = await client.post(
            f"/admin/tenants/{tenant.id}/{path}", headers=ADMIN_HEADERS, json={"reason": "Impago"}
        )
        assert response.status_code == 202, response.text
        await run_license_operation(engine, response.json()["operation_id"], fake_stack)
        if synchronized:
            await sync()
        assert set(routes) == expected

    for channel in formats:
        config = await get_source_config(db_session, tenant.id, channel)
        await db_session.refresh(config)
        config.status = SourceConfigStatus.DISABLED
    await db_session.commit()
    await sync()
    assert set(routes) == {rappi}
