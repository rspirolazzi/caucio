from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from admin_api.domain.provisioning import (
    AttemptStatus,
    CleanupStatus,
    ProvisioningAttempt,
    ResourceStatus,
    SecretReference,
    TenantResource,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.fakes import build_fake_stack
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.provisioning.intake import create_retry_attempt
from admin_api.services.provisioning.orchestrator import ProvisioningFailed
from admin_api.services.provisioning.rollback import cleanup_attempt
from tests.helpers import OPERATOR, intake_tenant, run_attempt

FAILURE_STEPS = [
    "prepare_secrets",
    "keygate_customer",
    "keygate_license",
    "convoy_project",
    "convoy_endpoint",
    "convoy_source:rappi",
    "n8n_project",
    "n8n_workflow:rappi",
    "tenant_database",
    "medusa_instance",
    "medusa_bootstrap",
    "initial_users",
    "health_check",
]


@pytest.mark.parametrize("failure_step", FAILURE_STEPS)
@pytest.mark.asyncio
async def test_failure_marks_tenant_and_cleanup_removes_resources(
    db_session, settings, failure_step
) -> None:
    stack = build_fake_stack(failure_step)
    result = await intake_tenant(
        db_session, name=f"Cliente {failure_step.replace(':', '-')}"
    )
    with pytest.raises(ProvisioningFailed) as exc:
        await run_attempt(
            db_session,
            attempt_id=result.attempt.id,
            stack=stack,
            settings=settings,
        )
    assert exc.value.code
    await db_session.refresh(result.attempt)
    attempt = await db_session.get(ProvisioningAttempt, result.attempt.id)
    tenant = await db_session.get(Tenant, result.tenant.id)
    assert attempt is not None and tenant is not None
    assert attempt.status == AttemptStatus.FAILED
    assert attempt.cleanup_status == CleanupStatus.PENDING
    assert attempt.failed_step is not None
    assert tenant.status == TenantStatus.PROVISIONING_FAILED

    assert await cleanup_attempt(
        db_session, attempt_id=result.attempt.id, stack=stack
    )
    await db_session.refresh(attempt)
    assert attempt.cleanup_status == CleanupStatus.SUCCEEDED

    resources = (
        await db_session.execute(
            select(TenantResource).where(TenantResource.attempt_id == result.attempt.id)
        )
    ).scalars().all()
    assert all(resource.status == ResourceStatus.DELETED for resource in resources)

    secrets = (
        await db_session.execute(
            select(SecretReference).where(
                SecretReference.attempt_id == result.attempt.id
            )
        )
    ).scalars().all()
    assert all(secret.status == "deleted" for secret in secrets)

    # Cleanup is idempotent.
    assert await cleanup_attempt(
        db_session, attempt_id=result.attempt.id, stack=stack
    )


@pytest.mark.asyncio
async def test_retry_after_cleanup_creates_new_attempt_and_activates(
    db_session, settings
) -> None:
    failing = build_fake_stack("convoy_project")
    result = await intake_tenant(db_session, name="Cliente Reintento")
    with pytest.raises(ProvisioningFailed):
        await run_attempt(
            db_session,
            attempt_id=result.attempt.id,
            stack=failing,
            settings=settings,
        )
    assert await cleanup_attempt(
        db_session, attempt_id=result.attempt.id, stack=failing
    )

    retry = await create_retry_attempt(
        db_session,
        result.tenant.id,
        str(uuid.uuid4()),
        OPERATOR,
    )
    assert retry.replayed is False
    assert retry.attempt.id != result.attempt.id
    assert retry.attempt.tenant_id == result.tenant.id
    assert retry.tenant.status == TenantStatus.PROVISIONING

    success = build_fake_stack()
    await run_attempt(
        db_session,
        attempt_id=retry.attempt.id,
        stack=success,
        settings=settings,
    )
    tenant = await db_session.get(Tenant, result.tenant.id)
    attempt = await db_session.get(ProvisioningAttempt, retry.attempt.id)
    assert tenant is not None and tenant.status == TenantStatus.ACTIVE
    assert attempt is not None and attempt.status == AttemptStatus.SUCCEEDED


@pytest.mark.asyncio
async def test_cleanup_failure_is_retryable(db_session, settings, monkeypatch) -> None:
    stack = build_fake_stack("convoy_endpoint")
    result = await intake_tenant(db_session, name="Cliente Cleanup")
    with pytest.raises(ProvisioningFailed):
        await run_attempt(
            db_session,
            attempt_id=result.attempt.id,
            stack=stack,
            settings=settings,
        )

    original_delete = stack.convoy.delete_project

    async def fail_delete(project_ref):
        raise IntegrationError("CONVOY_UNAVAILABLE", "temporary cleanup failure")

    monkeypatch.setattr(stack.convoy, "delete_project", fail_delete)
    assert not await cleanup_attempt(
        db_session, attempt_id=result.attempt.id, stack=stack
    )
    attempt = await db_session.get(ProvisioningAttempt, result.attempt.id)
    assert attempt is not None
    assert attempt.cleanup_status == CleanupStatus.FAILED

    monkeypatch.setattr(stack.convoy, "delete_project", original_delete)
    assert await cleanup_attempt(
        db_session, attempt_id=result.attempt.id, stack=stack
    )
    await db_session.refresh(attempt)
    assert attempt.cleanup_status == CleanupStatus.SUCCEEDED
