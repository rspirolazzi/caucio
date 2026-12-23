from __future__ import annotations

import pytest
from sqlalchemy import select

from admin_api.domain.provisioning import (
    AttemptStatus,
    ResourceStatus,
    ResourceType,
    SecretReference,
    TenantResource,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.fakes import build_fake_stack
from admin_api.services.provisioning.orchestrator import ProvisioningFailed
from admin_api.services.provisioning.queries import load_tenant_detail
from tests.helpers import intake_tenant, run_attempt


@pytest.mark.asyncio
async def test_provisioning_happy_path_creates_active_tenant(
    db_session, fake_stack, settings
) -> None:
    result = await intake_tenant(
        db_session,
        name="Cliente Demo",
        channels=["rappi", "pedidosya"],
        initial_users=[{"email": "admin@cliente-demo.example", "role": "admin"}],
    )
    await run_attempt(
        db_session, attempt_id=result.attempt.id, stack=fake_stack, settings=settings
    )

    tenant = await db_session.get(Tenant, result.tenant.id)
    assert tenant is not None
    assert tenant.status == TenantStatus.ACTIVE

    detail = await load_tenant_detail(db_session, result.tenant.id)
    assert detail.status == TenantStatus.ACTIVE
    assert detail.current_attempt is not None
    assert detail.current_attempt.status == AttemptStatus.SUCCEEDED.value
    assert detail.current_attempt.cleanup_status == "not_required"
    assert detail.component_references.keygate_customer_id
    assert detail.component_references.keygate_license_id
    assert detail.component_references.convoy_project_id
    assert detail.component_references.n8n_project_id
    assert detail.component_references.medusa_instance_id
    assert detail.component_references.medusa_database_name
    assert detail.component_references.redis_db_index == 1
    assert detail.panel_users[0].email == "admin@cliente-demo.example"
    assert detail.panel_users[0].role == "admin"
    assert detail.panel_users[0].status == "active"
    assert {check.component for check in detail.health} == {
        "keygate",
        "convoy",
        "n8n",
        "medusa",
    }

    resources = (
        await db_session.execute(
            select(TenantResource).where(TenantResource.attempt_id == result.attempt.id)
        )
    ).scalars().all()
    resource_types = {resource.resource_type for resource in resources}
    assert ResourceType.KEYGATE_CUSTOMER in resource_types
    assert ResourceType.KEYGATE_LICENSE in resource_types
    assert ResourceType.CONVOY_PROJECT in resource_types
    assert ResourceType.CONVOY_ENDPOINT in resource_types
    assert ResourceType.CONVOY_SOURCE in resource_types
    assert ResourceType.CONVOY_SUBSCRIPTION in resource_types
    assert ResourceType.N8N_PROJECT in resource_types
    assert ResourceType.N8N_WORKFLOW in resource_types
    assert ResourceType.TENANT_DB in resource_types
    assert ResourceType.TENANT_DB_ROLE in resource_types
    assert ResourceType.MEDUSA_INSTANCE in resource_types
    assert ResourceType.PANEL_USER in resource_types
    assert ResourceType.REDIS_INDEX in resource_types
    assert all(
        resource.status in {ResourceStatus.READY, ResourceStatus.DELETED}
        for resource in resources
    )

    secret_refs = (
        await db_session.execute(
            select(SecretReference).where(SecretReference.attempt_id == result.attempt.id)
        )
    ).scalars().all()
    names = {secret.secret_name for secret in secret_refs}
    assert "tenant_db_password" in names
    assert "medusa_jwt_secret" in names
    assert "medusa_cookie_secret" in names
    assert "keygate_license_key" in names
    assert any(name.startswith("initial_user_password:") for name in names)
    serialized = " ".join(
        [secret.store_reference for secret in secret_refs]
        + [str(resource.resource_metadata) for resource in resources]
    )
    assert "fake-license-" not in serialized
    assert "Tmp-" not in serialized


@pytest.mark.asyncio
async def test_healthcheck_failure_leaves_tenant_not_active(db_session, settings) -> None:
    result = await intake_tenant(db_session, name="Cliente Sano")
    failing_stack = build_fake_stack("health_check")
    with pytest.raises(ProvisioningFailed):
        await run_attempt(
            db_session,
            attempt_id=result.attempt.id,
            stack=failing_stack,
            settings=settings,
        )
    tenant = await db_session.get(Tenant, result.tenant.id)
    assert tenant is not None
    assert tenant.status == TenantStatus.PROVISIONING_FAILED
