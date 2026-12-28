from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
import respx
from sqlalchemy import func, select

from admin_api.core.config import get_settings
from admin_api.db.base import utcnow
from admin_api.domain.operators import OperatorRole
from admin_api.domain.provisioning import HealthComponent, HealthStatus, TenantHealthCheck
from admin_api.domain.tenant import TenantStatus
from admin_api.integrations.health import HttpHealthProbe
from admin_api.integrations.medusa import MedusaAdapter
from admin_api.integrations.protocols import ExternalRef, HealthResult
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant
from tests.operator_helpers import open_session

COMPONENTS = ["keygate", "convoy", "n8n", "medusa"]


async def check(client, tenant, headers=ADMIN_HEADERS):
    return await client.post(f"/admin/tenants/{tenant.id}/health-checks", headers=headers)


async def detail(client, tenant):
    response = await client.get(f"/admin/tenants/{tenant.id}", headers=ADMIN_HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_reader_finds_what_is_down(
    client, db_session, session_factory, fake_stack, settings, monkeypatch
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    before = await detail(client, tenant)

    async def check_all(context, medusa):
        assert context.tenant_id == tenant.id and medusa.external_id
        return [
            HealthResult(name, name != "convoy", 12, "CONVOY_UNAVAILABLE" if name == "convoy" else None)
            for name in COMPONENTS
        ]

    monkeypatch.setattr(fake_stack.health_probe, "check_all", check_all)
    _, headers = await open_session(session_factory, role=OperatorRole.READ)
    response = await check(client, tenant, headers)
    assert response.status_code == 200, response.text
    items = {item.pop("component"): item for item in response.json()["items"]}
    assert list(items) == COMPONENTS
    assert all(item.pop("checked_at") for item in items.values())
    assert items["convoy"] == {
        "status": "unhealthy", "latency_ms": 12, "error_code": "CONVOY_UNAVAILABLE",
    }
    assert items["medusa"] == {"status": "healthy", "latency_ms": 12, "error_code": None}

    after = await detail(client, tenant)
    assert {item["component"]: item["status"] for item in after.pop("health")} == {
        "keygate": "healthy", "convoy": "unhealthy", "n8n": "healthy", "medusa": "healthy",
    }
    # Nothing else is different, not even the date of the last change.
    before.pop("health")
    assert after == before


async def test_the_detail_has_the_last_check_of_each_component(
    client, db_session, fake_stack, settings
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    attempt = await db_session.scalar(select(TenantHealthCheck.attempt_id).limit(1))
    now = utcnow()
    for minutes, status in ((5, HealthStatus.UNHEALTHY), (10, HealthStatus.HEALTHY)):
        db_session.add(TenantHealthCheck(
            tenant_id=tenant.id, attempt_id=attempt, component=HealthComponent.N8N,
            status=status, checked_at=now + timedelta(minutes=minutes), latency_ms=minutes,
        ))
    await db_session.commit()
    health = (await detail(client, tenant))["health"]
    assert [item["component"] for item in health] == COMPONENTS
    n8n = health[2]
    assert (n8n["status"], n8n["latency_ms"]) == ("healthy", 10)


@pytest.mark.parametrize("status", [TenantStatus.PROVISIONING, TenantStatus.PROVISIONING_FAILED])
async def test_only_after_the_provisioning(client, db_session, status) -> None:
    tenant = (await intake_tenant(db_session)).tenant
    tenant.status = status
    await db_session.commit()
    response = await check(client, tenant)
    assert (response.status_code, response.json()["code"]) == (409, "INVALID_TENANT_STATUS")
    assert await db_session.scalar(select(func.count(TenantHealthCheck.id))) == 0


async def test_a_suspended_tenant(client, db_session, fake_stack, settings) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    tenant.status = TenantStatus.SUSPENDED
    await db_session.commit()
    assert (await check(client, tenant)).status_code == 200
    await db_session.refresh(tenant)
    assert tenant.status == TenantStatus.SUSPENDED


async def test_unknown_tenant(client) -> None:
    response = await client.post(
        "/admin/tenants/6a0f4b3e-4a43-4c39-9d0e-0b7a3b1f0c11/health-checks", headers=ADMIN_HEADERS
    )
    assert (response.status_code, response.json()["code"]) == (404, "TENANT_NOT_FOUND")


@respx.mock
async def test_the_probe_measures_each_component() -> None:
    settings = get_settings().model_copy(update={
        "keygate_base_url": "http://keygate.test", "convoy_base_url": "http://convoy.test",
        "n8n_base_url": "http://n8n.test",
    })
    respx.get("http://keygate.test/health").respond(200)
    respx.get("http://convoy.test/health").mock(side_effect=httpx.ConnectError("down"))
    respx.get("http://n8n.test/healthz").respond(500)
    respx.get("http://medusa-backend-demo:9000/health").respond(200)
    probe = HttpHealthProbe(settings, MedusaAdapter(settings, docker_runtime=None))
    results = await probe.check_all(None, ExternalRef("medusa-backend-demo"))
    assert [(item.component, item.healthy, item.error_code) for item in results] == [
        ("keygate", True, None),
        ("convoy", False, "CONVOY_UNAVAILABLE"),
        ("n8n", False, "N8N_UNHEALTHY"),
        ("medusa", True, None),
    ]
    assert all(item.latency_ms is not None and item.latency_ms >= 0 for item in results)
