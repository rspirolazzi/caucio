from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest

from admin_api.domain.channels import Channel
from admin_api.integrations.fakes import build_fake_stack
from admin_api.integrations.protocols import IntegrationError, ProvisioningContext
from admin_api.services.ingestion.channel_profiles import TEST_FORMAT, get_channel_profile

PROFILE = get_channel_profile(Channel.RAPPI, TEST_FORMAT)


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


@pytest.mark.asyncio
async def test_fake_stack_supports_latency_failure_and_duplicates() -> None:
    stack = build_fake_stack(latency_seconds=0.01)
    ctx = _context()
    with patch("admin_api.integrations.fakes.asyncio.sleep", new=AsyncMock()) as sleep:
        first = await stack.keygate.ensure_customer(ctx)
    sleep.assert_awaited_once_with(0.01)

    second = await stack.keygate.ensure_customer(ctx)
    assert second.external_id == first.external_id
    assert stack.state.customers == {str(ctx.tenant_id): first.external_id}

    failing = build_fake_stack("keygate_customer")
    with pytest.raises(IntegrationError):
        await failing.keygate.ensure_customer(ctx)


@pytest.mark.asyncio
async def test_fake_stack_supports_suspension() -> None:
    stack = build_fake_stack()
    ctx = _context()
    ref = (await stack.keygate.ensure_license(await stack.keygate.ensure_customer(ctx), ctx)).ref
    stack.state.failures.add("keygate_suspend")
    with pytest.raises(IntegrationError):
        await stack.keygate.suspend_license(ref)
    stack.state.failures.clear()
    for _ in range(2):
        await stack.keygate.suspend_license(ref)
    await stack.keygate.change_plan(ref, await stack.keygate.get_plan("pro"))
    state = await stack.keygate.get_license(ref)
    assert (state.status, state.plan_code, state.max_sources) == ("suspended", "pro", 5)
    await stack.keygate.reinstate_license(ref)
    assert (await stack.keygate.get_license(ref)).usable
    await stack.keygate.revoke_license(ref)
    with pytest.raises(IntegrationError) as exc:
        await stack.keygate.reinstate_license(ref)
    assert exc.value.code == "KEYGATE_LICENSE_REVOKED"

    workflow = await stack.n8n.ensure_workflow(Channel.RAPPI, ctx, profile=PROFILE)
    await stack.n8n.deactivate_workflow(workflow)
    assert stack.state.inactive_workflows == {workflow.external_id}
    await stack.n8n.ensure_workflow(Channel.RAPPI, ctx, profile=PROFILE)
    assert stack.state.inactive_workflows == set()
