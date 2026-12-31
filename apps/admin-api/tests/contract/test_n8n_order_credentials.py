from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
import pytest
import respx

from admin_api.domain.channels import Channel
from admin_api.integrations.n8n import N8nAdapter
from admin_api.integrations.protocols import ExternalRef, ProvisioningContext
from admin_api.services.ingestion.channel_profiles import TEST_FORMAT, get_channel_profile

PROFILE = get_channel_profile(Channel.RAPPI, TEST_FORMAT)


@pytest.mark.asyncio
@respx.mock
async def test_n8n_credential_is_per_tenant_header_auth() -> None:
    respx.get("http://n8n.test/api/v1/credentials").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    create = respx.post("http://n8n.test/api/v1/credentials").mock(
        return_value=httpx.Response(201, json={"id": "credential-1"})
    )
    adapter = N8nAdapter(
        base_url="http://n8n.test",
        token="n8n-api-key",
        template_dir=".",
    )
    ctx = ProvisioningContext(
        tenant_id=uuid.uuid4(),
        attempt_id=uuid.uuid4(),
        slug="cliente-demo",
        tenant_name="Cliente Demo",
        country_code="AR",
        plan_code="starter",
        channels=(Channel.RAPPI,),
        platform_domain="localhost",
    )
    result = await adapter.ensure_credential(
        ctx, header_name="X-Internal-Token", token="tenant-internal-token"
    )
    assert result.external_id == "credential-1"
    request = create.calls[0].request
    assert request.headers["X-N8N-API-KEY"] == "n8n-api-key"
    body = json.loads(request.content)
    assert body["name"] == "medusa-cliente-demo"
    assert body["type"] == "httpHeaderAuth"
    assert body["data"] == {"name": "X-Internal-Token", "value": "tenant-internal-token"}


@pytest.mark.asyncio
@respx.mock
async def test_n8n_workflow_uses_credential_and_parameterized_medusa_url() -> None:
    root = Path(__file__).resolve().parents[4]
    template_dir = root / "automation" / "n8n" / "templates"
    respx.get("http://n8n.test/api/v1/workflows").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    create = respx.post("http://n8n.test/api/v1/workflows").mock(
        return_value=httpx.Response(201, json={"id": "workflow-1"})
    )
    respx.post("http://n8n.test/api/v1/workflows/workflow-1/activate").mock(
        return_value=httpx.Response(200, json={"id": "workflow-1"})
    )
    adapter = N8nAdapter(
        base_url="http://n8n.test",
        token="n8n-api-key",
        template_dir=str(template_dir),
    )
    ctx = ProvisioningContext(
        tenant_id=uuid.uuid4(),
        attempt_id=uuid.uuid4(),
        slug="cliente-demo",
        tenant_name="Cliente Demo",
        country_code="AR",
        plan_code="starter",
        channels=(Channel.RAPPI,),
        platform_domain="localhost",
    )
    workflow = await adapter.ensure_workflow(
        Channel.RAPPI,
        ctx,
        profile=PROFILE,
        credential_ref=ExternalRef("credential-1"),
        parameters={"convoy_endpoint_secret": "endpoint-secret"},
    )
    assert workflow.external_id == "workflow-1"
    body = json.loads(create.calls[0].request.content)
    assert body["name"] == "cliente-demo-rappi-workflow"
    nodes = {node["name"]: node for node in body["nodes"]}
    assert nodes["Upsert Medusa"]["parameters"]["url"] == (
        "http://medusa-backend-cliente-demo:9000/internal/orders"
    )
    assert nodes["Upsert Medusa"]["credentials"]["httpHeaderAuth"]["id"] == "credential-1"
    assert "tenant-internal-token" not in json.dumps(body)
    assert "endpoint-secret" in json.dumps(body)
    normalize_code = nodes["Normalize order"]["parameters"]["jsCode"]
    assert '"in_preparation": "IN_PREPARATION"' in normalize_code
    assert 'mapping_version: "test-v1"' in normalize_code
    assert workflow.metadata["mapping_version"] == "test-v1"
