from __future__ import annotations

import json
import uuid

import httpx
import pytest
import respx

from admin_api.domain.channels import Channel
from admin_api.integrations.convoy import ConvoyAdapter
from admin_api.integrations.protocols import ProvisioningContext
from admin_api.services.ingestion.channel_profiles import get_channel_profile


def context(channel: Channel = Channel.RAPPI) -> ProvisioningContext:
    return ProvisioningContext(
        tenant_id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        attempt_id=uuid.uuid4(),
        slug="cliente-demo",
        tenant_name="Cliente Demo",
        country_code="AR",
        plan_code="starter",
        channels=(channel,),
        platform_domain="localhost",
    )


@respx.mock
@pytest.mark.asyncio
async def test_convoy_creates_incoming_project_with_personal_key_and_project_key() -> None:
    respx.get("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(404, json={"message": "not found"})
    )
    create = respx.post("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(
            201,
            json={
                "data": {
                    "project": {"uid": "project-1"},
                    "api_key": {"key": "project-api-key"},
                }
            },
        )
    )
    adapter = ConvoyAdapter(
        base_url="http://convoy.test",
        token="personal-token",
        organisation_id="org-1",
        retry_policy={"type": "exponential", "duration": 30, "retry_count": 5},
    )
    result = await adapter.ensure_project(context())
    assert result.external_id == "project-1"
    assert result.metadata["project_api_key"] == "project-api-key"
    request = create.calls[0].request
    assert request.headers["Authorization"] == "Bearer personal-token"
    assert request.url.params["orgID"] == "org-1"
    body = json.loads(request.content)
    assert body["type"] == "incoming"
    assert body["config"]["strategy"] == {
        "type": "exponential",
        "duration": 30,
        "retry_count": 5,
    }
    assert body["config"]["signature"] == {
        "header": "X-Convoy-Signature",
        "versions": [{"hash": "SHA256", "encoding": "hex"}],
    }
    assert body["config"]["replay_attacks_prevention_enabled"] is True
    assert body["config"]["add_event_id_trace_headers"] is True


@respx.mock
@pytest.mark.asyncio
async def test_convoy_source_has_hmac_idempotency_profile_and_url() -> None:
    respx.get("http://convoy.test/api/v1/projects/project-1/sources").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    create = respx.post("http://convoy.test/api/v1/projects/project-1/sources").mock(
        return_value=httpx.Response(
            201,
            json={
                "data": {
                    "source": {
                        "uid": "source-1",
                        "url": "http://convoy.test/ingest/source-1",
                    }
                }
            },
        )
    )
    profile = get_channel_profile(Channel.RAPPI)
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    result = await adapter.ensure_source(
        type("Ref", (), {"external_id": "project-1", "metadata": {}})(),  # type: ignore[arg-type]
        Channel.RAPPI,
        ctx=context(),
        profile=profile,
        hmac_secret="hmac-secret",
        project_token="project-api-key",
    )
    assert result.external_id == "source-1"
    assert result.metadata["url"] == "http://convoy.test/ingest/source-1"
    request = create.calls[0].request
    assert request.headers["Authorization"] == "Bearer project-api-key"
    body = json.loads(request.content)
    assert body["type"] == "http"
    assert body["idempotency_keys"] == ["request.body.event_id"]
    assert body["verifier"]["hmac"]["header"] == "X-Test-Signature"
    assert body["verifier"]["hmac"]["hash"] == "sha256"
    assert body["verifier"]["hmac"]["encoding"] == "hex"
    assert body["verifier"]["hmac"]["secret"] == "hmac-secret"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_endpoint_is_per_channel_with_owner_url_and_secret() -> None:
    respx.get("http://convoy.test/api/v1/projects/project-1/endpoints").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    create = respx.post("http://convoy.test/api/v1/projects/project-1/endpoints").mock(
        return_value=httpx.Response(
            201,
            json={"data": {"endpoint": {"uid": "endpoint-rappi"}}},
        )
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    result = await adapter.ensure_endpoint(
        type("Ref", (), {"external_id": "project-1", "metadata": {}})(),  # type: ignore[arg-type]
        Channel.RAPPI,
        ctx=context(),
        webhook_url="https://n8n.test/webhook/webhooks/cliente-demo/rappi",
        endpoint_secret="endpoint-secret",
        project_token="project-api-key",
    )
    assert result.external_id == "endpoint-rappi"
    body = json.loads(create.calls[0].request.content)
    assert body["name"] == "cliente-demo-rappi-endpoint"
    assert body["owner_id"] == "11111111-1111-1111-1111-111111111111"
    assert body["url"] == "https://n8n.test/webhook/webhooks/cliente-demo/rappi"
    assert body["secret"] == "endpoint-secret"
    assert create.calls[0].request.headers["Authorization"] == "Bearer project-api-key"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_subscription_overrides_retry_policy() -> None:
    respx.get("http://convoy.test/api/v1/projects/project-1/subscriptions").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    create = respx.post("http://convoy.test/api/v1/projects/project-1/subscriptions").mock(
        return_value=httpx.Response(201, json={"data": {"subscription": {"uid": "sub-1"}}})
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    retry = {"type": "exponential", "duration": 30, "retry_count": 5}
    result = await adapter.ensure_subscription(
        type("Ref", (), {"external_id": "project-1", "metadata": {}})(),  # type: ignore[arg-type]
        type("Ref", (), {"external_id": "source-1", "metadata": {}})(),  # type: ignore[arg-type]
        type("Ref", (), {"external_id": "endpoint-1", "metadata": {}})(),  # type: ignore[arg-type]
        Channel.RAPPI,
        ctx=context(),
        retry_policy=retry,
        project_token="project-api-key",
    )
    assert result.external_id == "sub-1"
    body = json.loads(create.calls[0].request.content)
    assert body["source_id"] == "source-1"
    assert body["endpoint_id"] == "endpoint-1"
    assert body["config"]["strategy"] == retry
    assert create.calls[0].request.headers["Authorization"] == "Bearer project-api-key"
