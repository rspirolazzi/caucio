from __future__ import annotations

import uuid
from pathlib import Path

import httpx
import pytest
import respx

from admin_api.domain.channels import Channel
from admin_api.integrations.convoy import ConvoyAdapter
from admin_api.integrations.keygate import KeygateAdapter
from admin_api.integrations.medusa import MedusaAdapter
from admin_api.integrations.n8n import N8nAdapter
from admin_api.integrations.protocols import IntegrationError, ProvisioningContext


def context(*, channels: list[Channel] | None = None) -> ProvisioningContext:
    return ProvisioningContext(
        tenant_id=uuid.uuid4(),
        attempt_id=uuid.uuid4(),
        slug="cliente-demo",
        tenant_name="Cliente Demo",
        country_code="AR",
        plan_code="starter",
        channels=tuple(channels or [Channel.RAPPI]),
        platform_domain="localhost",
    )


@respx.mock
@pytest.mark.asyncio
async def test_keygate_adapter_creates_license_for_tenant() -> None:
    ctx = context()
    respx.get("http://keygate.test/api/v1/admin/licenses").mock(
        return_value=httpx.Response(
            200, json={"success": True, "data": {"licenses": []}}
        )
    )
    respx.post("http://keygate.test/api/v1/admin/licenses").mock(
        return_value=httpx.Response(
            201,
            json={
                "success": True,
                "data": {"id": "license-1", "license_key": "key-1"},
            },
        )
    )
    adapter = KeygateAdapter(
        base_url="http://keygate.test",
        token="token",
        product_id="product-1",
        plan_id="plan-1",
    )
    customer = await adapter.ensure_customer(ctx)
    license_result = await adapter.ensure_license(customer, ctx)
    assert customer.external_id == str(ctx.tenant_id)
    assert license_result.ref.external_id == "license-1"
    assert license_result.license_key == "key-1"


@respx.mock
@pytest.mark.asyncio
async def test_keygate_adapter_reuses_existing_license_key() -> None:
    ctx = context()
    respx.get("http://keygate.test/api/v1/admin/licenses").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": {"licenses": [{"id": "license-1", "status": "active"}]},
            },
        )
    )
    respx.get("http://keygate.test/api/v1/admin/licenses/license-1/key").mock(
        return_value=httpx.Response(
            200, json={"success": True, "data": {"license_key": "key-1"}}
        )
    )
    adapter = KeygateAdapter(
        base_url="http://keygate.test",
        token="token",
        product_id="product-1",
        plan_id="plan-1",
    )
    customer = await adapter.ensure_customer(ctx)
    license_result = await adapter.ensure_license(customer, ctx)
    assert license_result.ref.external_id == "license-1"
    assert license_result.license_key == "key-1"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_adapter_reuses_project() -> None:
    respx.get("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "project-1"}]})
    )
    respx.put("http://convoy.test/api/v1/projects/project-1").mock(
        return_value=httpx.Response(200, json={"data": {"project": {"uid": "project-1"}}})
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="token")
    result = await adapter.ensure_project(context())
    assert result.external_id == "project-1"


@respx.mock
@pytest.mark.asyncio
async def test_n8n_adapter_requires_projects_capability() -> None:
    respx.get("http://n8n.test/api/v1/projects").mock(
        return_value=httpx.Response(403, json={"message": "not available"})
    )
    adapter = N8nAdapter(base_url="http://n8n.test", token="key", template_dir=".")
    assert await adapter.capabilities() is False
    with pytest.raises(IntegrationError) as exc:
        await adapter.ensure_project(context())
    assert exc.value.code == "N8N_PROJECTS_UNAVAILABLE"


@respx.mock
@pytest.mark.asyncio
async def test_n8n_adapter_clones_workflow_template() -> None:
    root = Path(__file__).resolve().parents[4]
    template_dir = root / "automation" / "n8n" / "templates"
    respx.get("http://n8n.test/api/v1/projects").mock(
        side_effect=[
            httpx.Response(200, json={"items": [{"id": "project-1"}]}),
            httpx.Response(200, json={"items": [{"id": "project-1"}]}),
        ]
    )
    respx.get("http://n8n.test/api/v1/workflows").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    respx.post("http://n8n.test/api/v1/workflows").mock(
        return_value=httpx.Response(201, json={"id": "workflow-1"})
    )
    respx.post("http://n8n.test/api/v1/workflows/workflow-1/activate").mock(
        return_value=httpx.Response(200, json={"id": "workflow-1", "active": True})
    )
    adapter = N8nAdapter(
        base_url="http://n8n.test",
        token="key",
        template_dir=str(template_dir),
    )
    ctx = context()
    project = await adapter.ensure_project(ctx)
    workflow = await adapter.ensure_workflow(project, Channel.RAPPI, ctx)
    assert workflow.external_id == "workflow-1"
    assert workflow.metadata["template_version"]


@respx.mock
@pytest.mark.asyncio
async def test_medusa_adapter_health_uses_tenant_endpoint(settings) -> None:
    respx.get("http://medusa-1:9000/health").mock(
        return_value=httpx.Response(200, json={"status": "ok"})
    )
    fake_docker = object()
    adapter = MedusaAdapter(settings, fake_docker)  # type: ignore[arg-type]
    result = await adapter.health(
        type("Ref", (), {"external_id": "medusa-1", "metadata": {}})()
    )
    assert result.healthy is True
    assert result.component == "medusa"
