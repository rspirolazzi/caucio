from __future__ import annotations

import json
import uuid

import httpx
import pytest
import respx

from admin_api.domain.channels import Channel
from admin_api.integrations.convoy import ConvoyAdapter
from admin_api.integrations.protocols import ExternalRef, ProvisioningContext
from admin_api.services.ingestion.channel_profiles import TEST_FORMAT, get_channel_profile


def _context() -> ProvisioningContext:
    return ProvisioningContext(
        tenant_id=uuid.uuid4(),
        attempt_id=uuid.uuid4(),
        slug="cliente-demo",
        tenant_name="Cliente Demo",
        country_code="AR",
        plan_code="starter",
        channels=(Channel.RAPPI,),
        platform_domain="localhost",
    )


@respx.mock
@pytest.mark.asyncio
async def test_project_defaults_are_exponential_five_retries_thirty_seconds() -> None:
    respx.get("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    create = respx.post("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(201, json={"data": {"project": {"uid": "project-1"}}})
    )
    adapter = ConvoyAdapter(
        base_url="http://convoy.test",
        token="personal",
        retry_policy={"type": "exponential", "duration": 30, "retry_count": 5},
    )
    await adapter.ensure_project()
    body = json.loads(create.calls[0].request.content)
    assert body["config"]["strategy"] == {
        "type": "exponential",
        "duration": 30,
        "retry_count": 5,
    }


@respx.mock
@pytest.mark.asyncio
async def test_subscription_override_uses_channel_profile_retry_policy() -> None:
    profile = get_channel_profile(Channel.RAPPI, TEST_FORMAT)
    assert profile.retry_policy["retry_count"] == 5
    assert profile.retry_policy["duration"] == 30
    assert profile.retry_policy["type"] == "exponential"
    respx.get("http://convoy.test/api/v1/projects/project-1/subscriptions").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    respx.post("http://convoy.test/api/v1/projects/project-1/subscriptions").mock(
        return_value=httpx.Response(201, json={"data": {"subscription": {"uid": "sub-1"}}})
    )
    update = respx.put("http://convoy.test/api/v1/projects/project-1/subscriptions/sub-1").mock(
        return_value=httpx.Response(202, json={"data": {"uid": "sub-1"}})
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal")
    await adapter.ensure_subscription(
        ExternalRef("project-1"),
        ExternalRef("source-1"),
        ExternalRef("endpoint-1"),
        Channel.RAPPI,
        ctx=_context(),
        retry_policy=profile.retry_policy,
    )
    # Convoy only stores the retries of a subscription when it is updated.
    body = json.loads(update.calls[0].request.content)
    assert body["retry_config"] == {**profile.retry_policy, "duration": "30s"}
