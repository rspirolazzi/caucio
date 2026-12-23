from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest

from admin_api.domain.channels import Channel
from admin_api.integrations.fakes import build_fake_stack
from admin_api.integrations.protocols import IntegrationError, ProvisioningContext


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
