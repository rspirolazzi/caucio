from __future__ import annotations

import pytest
from sqlalchemy import select

from admin_api.domain.channels import CredentialStatus
from admin_api.domain.provisioning import ResourceType, TenantResource
from admin_api.integrations.fakes import build_fake_stack
from admin_api.services.provisioning.queries import load_tenant_detail
from tests.helpers import intake_tenant, run_attempt


@pytest.mark.asyncio
async def test_only_selected_channels_are_provisioned(db_session, settings) -> None:
    stack = build_fake_stack()
    first = await intake_tenant(
        db_session, name="Cliente Rappi", channels=["rappi"]
    )
    second = await intake_tenant(
        db_session, name="Cliente Multi", channels=["pedidosya", "glovo"]
    )
    await run_attempt(
        db_session, attempt_id=first.attempt.id, stack=stack, settings=settings
    )
    await run_attempt(
        db_session, attempt_id=second.attempt.id, stack=stack, settings=settings
    )

    first_resources = (
        await db_session.execute(
            select(TenantResource).where(TenantResource.attempt_id == first.attempt.id)
        )
    ).scalars().all()
    second_resources = (
        await db_session.execute(
            select(TenantResource).where(TenantResource.attempt_id == second.attempt.id)
        )
    ).scalars().all()

    first_sources = {
        resource.resource_key
        for resource in first_resources
        if resource.resource_type == ResourceType.CONVOY_SOURCE
    }
    second_sources = {
        resource.resource_key
        for resource in second_resources
        if resource.resource_type == ResourceType.CONVOY_SOURCE
    }
    first_workflows = {
        resource.resource_key
        for resource in first_resources
        if resource.resource_type == ResourceType.N8N_WORKFLOW
    }
    second_workflows = {
        resource.resource_key
        for resource in second_resources
        if resource.resource_type == ResourceType.N8N_WORKFLOW
    }
    assert first_sources == {"source:rappi"}
    assert second_sources == {"source:pedidosya", "source:glovo"}
    assert first_workflows == {"workflow:rappi"}
    assert second_workflows == {"workflow:pedidosya", "workflow:glovo"}

    first_detail = await load_tenant_detail(db_session, first.tenant.id)
    second_detail = await load_tenant_detail(db_session, second.tenant.id)
    assert {state.channel.value for state in first_detail.channels} == {"rappi"}
    assert {state.channel.value for state in second_detail.channels} == {
        "pedidosya",
        "glovo",
    }
    assert all(
        state.credential_status == CredentialStatus.PENDING_CREDENTIALS
        for state in first_detail.channels + second_detail.channels
    )
