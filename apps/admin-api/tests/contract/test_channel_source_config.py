from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.domain.channels import Channel
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.ingestion.source_config import get_source_config
from tests.helpers import intake_tenant, run_attempt, sync_ingress_routes


async def _provisioned(db_session: AsyncSession, settings, stack):
    result = await intake_tenant(db_session, channels=["rappi", "pedidosya"])
    await run_attempt(
        db_session,
        attempt_id=result.attempt.id,
        stack=stack,
        settings=settings,
    )
    return result


@pytest.mark.asyncio
async def test_source_config_starts_pending_and_never_returns_secret(
    db_session, session_factory, settings, fake_stack, client, enqueue_calls
) -> None:
    result = await _provisioned(db_session, settings, fake_stack)
    tenant_id = str(result.tenant.id)

    response = await client.get(
        f"/admin/tenants/{tenant_id}/channels/rappi/source-config",
        headers={"Authorization": "Bearer test-token"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "pending_credentials"
    assert data["hmac_secret_configured"] is False
    assert data["webhook_url"].endswith(f"/webhooks/{result.tenant.slug}/rappi")
    assert "hmac_secret" not in data

    hmac_value = "raw-channel-secret-value"
    put = await client.put(
        f"/admin/tenants/{tenant_id}/channels/rappi/source-config",
        headers={"Authorization": "Bearer test-token"},
        json={"hmac_secret": hmac_value},
    )
    assert put.status_code == 200, put.text
    configured = put.json()
    assert configured["status"] == "configured"
    assert configured["hmac_secret_configured"] is True
    assert hmac_value not in put.text
    assert configured["verifier"]["header"] == "X-Test-Signature"
    assert configured["verifier"]["hash"] == "sha256"
    assert configured["idempotency_key_locations"] == ["request.body.event_id"]
    assert configured["retry_policy"] == {
        "type": "exponential",
        "duration": 30,
        "retry_count": 5,
    }
    assert ("routes", tenant_id) in enqueue_calls

    config = await get_source_config(db_session, result.tenant.id, Channel.RAPPI)
    assert config is not None
    if config.hmac_secret_ref is None:
        await db_session.refresh(config)
    assert config.hmac_secret_ref is not None
    assert await fake_stack.secret_store.read(config.hmac_secret_ref) == hmac_value
    await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
    assert config.route_name in fake_stack.state.traefik_routes

    detail = await client.get(
        f"/admin/tenants/{tenant_id}",
        headers={"Authorization": "Bearer test-token"},
    )
    assert detail.status_code == 200
    channels = {item["channel"]: item for item in detail.json()["channels"]}
    assert channels["rappi"]["ingestion_status"] == "configured"
    assert channels["rappi"]["webhook_url"].endswith("/webhooks/cliente-demo/rappi")


@pytest.mark.asyncio
async def test_source_config_auth_and_missing_resources(db_session, settings, fake_stack, client):
    result = await _provisioned(db_session, settings, fake_stack)
    tenant_id = str(result.tenant.id)

    unauthorized = await client.get(
        f"/admin/tenants/{tenant_id}/channels/rappi/source-config"
    )
    assert unauthorized.status_code == 401

    not_selected = await client.get(
        f"/admin/tenants/{tenant_id}/channels/cabify/source-config",
        headers={"Authorization": "Bearer test-token"},
    )
    assert not_selected.status_code == 404

    missing_tenant = await client.get(
        "/admin/tenants/00000000-0000-0000-0000-000000000000/channels/rappi/source-config",
        headers={"Authorization": "Bearer test-token"},
    )
    assert missing_tenant.status_code == 404


@pytest.mark.asyncio
async def test_source_config_dependency_failure_is_problem_503(
    db_session, settings, fake_stack, client, monkeypatch
) -> None:
    result = await _provisioned(db_session, settings, fake_stack)
    tenant_id = str(result.tenant.id)

    async def fail(*args, **kwargs):
        raise IntegrationError("CONVOY_UNAVAILABLE", "Convoy unavailable", transient=True)

    monkeypatch.setattr(fake_stack.convoy, "update_source", fail)
    response = await client.put(
        f"/admin/tenants/{tenant_id}/channels/rappi/source-config",
        headers={"Authorization": "Bearer test-token"},
        json={"hmac_secret": "secret"},
    )
    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "CONVOY_UNAVAILABLE"
    config = await get_source_config(db_session, result.tenant.id, Channel.RAPPI)
    assert config is not None and config.status.value == "pending_credentials"


@pytest.mark.asyncio
async def test_source_config_disable_enable_controls_route(
    db_session, session_factory, settings, fake_stack, client, enqueue_calls
) -> None:
    result = await _provisioned(db_session, settings, fake_stack)
    tenant_id = str(result.tenant.id)
    headers = {"Authorization": "Bearer test-token"}
    await client.put(
        f"/admin/tenants/{tenant_id}/channels/rappi/source-config",
        headers=headers,
        json={"hmac_secret": "secret"},
    )
    config = await get_source_config(db_session, result.tenant.id, Channel.RAPPI)
    assert config is not None
    await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
    assert config.route_name in fake_stack.state.traefik_routes

    disabled = await client.post(
        f"/admin/tenants/{tenant_id}/channels/rappi/source-config/disable",
        headers=headers,
    )
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"
    await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
    assert config.route_name not in fake_stack.state.traefik_routes

    enabled = await client.post(
        f"/admin/tenants/{tenant_id}/channels/rappi/source-config/enable",
        headers=headers,
    )
    assert enabled.status_code == 200
    assert enabled.json()["status"] == "configured"
    await sync_ingress_routes(session_factory, result.tenant.id, fake_stack)
    assert config.route_name in fake_stack.state.traefik_routes
    assert enqueue_calls.count(("routes", tenant_id)) >= 3
