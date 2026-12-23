from __future__ import annotations

import uuid

from admin_api.domain.provisioning import (
    AttemptStatus,
    CleanupStatus,
    ProvisioningAttempt,
    can_retry_cleanup,
    can_retry_provisioning,
    is_blocking_attempt,
)
from admin_api.domain.tenant import Tenant, TenantStatus


def _attempt(status: AttemptStatus, cleanup: CleanupStatus) -> ProvisioningAttempt:
    return ProvisioningAttempt(
        tenant_id=uuid.uuid4(),
        idempotency_key=str(uuid.uuid4()),
        request_hash="0" * 64,
        request_snapshot={},
        status=status,
        cleanup_status=cleanup,
    )


def _tenant(status: TenantStatus) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        slug="cliente-demo",
        name="Cliente Demo",
        country_code="AR",
        plan_code="starter",
        status=status,
    )


def test_blocking_attempt_covers_active_and_pending_cleanup() -> None:
    assert is_blocking_attempt(_attempt(AttemptStatus.QUEUED, CleanupStatus.NOT_REQUIRED))
    assert is_blocking_attempt(_attempt(AttemptStatus.RUNNING, CleanupStatus.NOT_REQUIRED))
    assert is_blocking_attempt(_attempt(AttemptStatus.FAILED, CleanupStatus.PENDING))
    assert is_blocking_attempt(_attempt(AttemptStatus.FAILED, CleanupStatus.FAILED))
    assert not is_blocking_attempt(_attempt(AttemptStatus.FAILED, CleanupStatus.SUCCEEDED))
    assert not is_blocking_attempt(_attempt(AttemptStatus.SUCCEEDED, CleanupStatus.NOT_REQUIRED))


def test_retry_requires_failed_tenant_and_completed_cleanup() -> None:
    failed = _attempt(AttemptStatus.FAILED, CleanupStatus.SUCCEEDED)
    assert can_retry_provisioning(_tenant(TenantStatus.PROVISIONING_FAILED), failed)
    assert not can_retry_provisioning(_tenant(TenantStatus.ACTIVE), failed)
    assert not can_retry_provisioning(
        _tenant(TenantStatus.PROVISIONING_FAILED),
        _attempt(AttemptStatus.FAILED, CleanupStatus.PENDING),
    )
    assert can_retry_cleanup(_attempt(AttemptStatus.FAILED, CleanupStatus.FAILED))
    assert not can_retry_cleanup(_attempt(AttemptStatus.FAILED, CleanupStatus.SUCCEEDED))
