from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import ConflictError, ErrorCode, NotFoundError
from admin_api.core.logging import get_logger
from admin_api.db.base import utcnow
from admin_api.domain.licensing import (
    LicenseAction,
    LicenseAuditAction,
    LicenseAuditOutcome,
    LicenseOperation,
    LicenseOperationStatus,
    LicenseOperationStep,
    LicenseStep,
)
from admin_api.domain.notifications import NotificationTenant
from admin_api.domain.provisioning import ResourceType
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.licensing.audit import record_audit
from admin_api.services.licensing.resources import tenant_resource
from admin_api.services.notifications.lifecycle import suspend_tenant

logger = get_logger(__name__)

SUSPENSION_STEPS = (
    LicenseStep.KEYGATE_LICENSE,
    LicenseStep.INGRESS_ROUTES,
    LicenseStep.CONVOY_ENDPOINTS,
    LicenseStep.N8N_WORKFLOWS,
    LicenseStep.MEDUSA_ACCESS,
)
REACTIVATION_STEPS = (*reversed(SUSPENSION_STEPS), LicenseStep.HEALTH_CHECK)
_STEPS = {
    LicenseAction.SUSPEND: SUSPENSION_STEPS,
    LicenseAction.REACTIVATE: REACTIVATION_STEPS,
}
# Status of the tenant before, during and after each operation.
_STATUSES = {
    LicenseAction.SUSPEND: (
        TenantStatus.ACTIVE, TenantStatus.SUSPENDING, TenantStatus.SUSPENDED,
    ),
    LicenseAction.REACTIVATE: (
        TenantStatus.SUSPENDED, TenantStatus.REACTIVATING, TenantStatus.ACTIVE,
    ),
}
# An operation owns the external services of the tenant until it finishes.
TRANSITIONAL = {TenantStatus.SUSPENDING, TenantStatus.REACTIVATING}
# Without news for this long, its message was lost or its worker died.
ABANDONED_AFTER = timedelta(minutes=2)


async def lock_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    """Read the tenant again and lock its row until the end of the transaction."""
    result = await session.execute(
        select(Tenant)
        .where(Tenant.id == tenant_id)
        # Does not wait for transactions that only insert rows that refer to the tenant.
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    tenant = result.scalars().first()
    if tenant is None:
        raise NotFoundError(code=ErrorCode.TENANT_NOT_FOUND, detail="Tenant not found")
    return tenant


async def current_operation(
    session: AsyncSession, tenant_id: uuid.UUID
) -> LicenseOperation | None:
    result = await session.execute(
        select(LicenseOperation).where(
            LicenseOperation.tenant_id == tenant_id,
            LicenseOperation.status != LicenseOperationStatus.SUCCEEDED,
        )
    )
    return result.scalars().first()


def unfinished_error(operation: LicenseOperation | None) -> ConflictError:
    if operation is not None and operation.status == LicenseOperationStatus.INCOMPLETE:
        return ConflictError(
            code=ErrorCode.LICENSE_OPERATION_INCOMPLETE,
            detail="A license operation of this tenant has pending steps",
        )
    return ConflictError(
        code=ErrorCode.LICENSE_OPERATION_IN_PROGRESS,
        detail="A license operation of this tenant is in progress",
    )


async def ensure_no_operation(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    """For other changes to the tenant. It keeps the row locked, so none can start meanwhile."""
    tenant = await lock_tenant(session, tenant_id)
    if tenant.status in TRANSITIONAL:
        raise unfinished_error(await current_operation(session, tenant_id))
    return tenant


async def _request(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    action: LicenseAction,
    reason: str | None,
    actor: str,
    license_revoked: bool = False,
) -> LicenseOperation | None:
    """Accept an operation. None if the tenant was already in its final status."""
    start, moving, final = _STATUSES[action]
    tenant = await lock_tenant(session, tenant_id)
    if tenant.status == final:
        return None
    rejection: ConflictError | None = None
    if tenant.status in TRANSITIONAL:
        current = await current_operation(session, tenant_id)
        if (
            tenant.status == moving
            and current is not None
            and current.status != LicenseOperationStatus.INCOMPLETE
        ):
            return current
        rejection = unfinished_error(current)
    elif tenant.status != start:
        rejection = ConflictError(
            code=ErrorCode.INVALID_TENANT_STATUS,
            detail=f"A tenant in status {tenant.status.value} does not accept: {action.value}",
        )
    elif license_revoked:
        rejection = ConflictError(
            code=ErrorCode.LICENSE_REVOKED, detail="The license of this tenant is revoked"
        )
    audit_action = LicenseAuditAction(action.value)
    if rejection is not None:
        record_audit(
            session,
            tenant_id=tenant_id,
            action=audit_action,
            outcome=LicenseAuditOutcome.REJECTED,
            actor=actor,
            reason=reason,
            error_code=rejection.code,
        )
        await session.commit()
        raise rejection

    operation = LicenseOperation(
        tenant_id=tenant_id,
        action=action,
        status=LicenseOperationStatus.QUEUED,
        reason=reason,
        requested_by=actor,
        last_requested_by=actor,
        steps=[
            LicenseOperationStep(step_key=step, step_order=order)
            for order, step in enumerate(_STEPS[action], start=1)
        ],
    )
    session.add(operation)
    await session.flush()
    tenant.status = moving
    # A tenant from before the notifications has nothing to pause.
    if (
        action == LicenseAction.SUSPEND
        and await session.get(NotificationTenant, tenant_id) is not None
    ):
        await suspend_tenant(session, tenant_id=tenant_id)
    record_audit(
        session,
        tenant_id=tenant_id,
        operation_id=operation.id,
        action=audit_action,
        outcome=LicenseAuditOutcome.REQUESTED,
        actor=actor,
        reason=reason,
    )
    await session.commit()
    return operation


async def request_suspension(
    session: AsyncSession, *, tenant_id: uuid.UUID, reason: str, actor: str
) -> LicenseOperation | None:
    """Accept a suspension. None if the tenant was already suspended."""
    return await _request(
        session, tenant_id=tenant_id, action=LicenseAction.SUSPEND, reason=reason, actor=actor
    )


async def _is_license_revoked(session: AsyncSession, tenant_id: uuid.UUID, stack: Any) -> bool:
    license_ref = await tenant_resource(session, tenant_id, ResourceType.KEYGATE_LICENSE)
    # Do not keep a transaction open during the call.
    await session.commit()
    if license_ref is None:
        return False
    try:
        state = await stack.keygate.get_license(license_ref)
    except IntegrationError as exc:
        # The step reads it again, so a failure here does not prevent the operation.
        logger.warning("license_read_failed", tenant_id=str(tenant_id), error_code=exc.code)
        return False
    return state is not None and state.status == "revoked"


async def request_reactivation(
    session: AsyncSession, *, tenant_id: uuid.UUID, reason: str | None, actor: str, stack: Any
) -> LicenseOperation | None:
    """Accept a reactivation. None if the tenant was already active."""
    tenant = await session.get(Tenant, tenant_id)
    # In any other status the answer does not depend on the license.
    revoked = (
        tenant is not None
        and tenant.status == TenantStatus.SUSPENDED
        and await _is_license_revoked(session, tenant_id, stack)
    )
    return await _request(
        session,
        tenant_id=tenant_id,
        action=LicenseAction.REACTIVATE,
        reason=reason,
        actor=actor,
        license_revoked=revoked,
    )


async def retry_operation(
    session: AsyncSession, *, tenant_id: uuid.UUID, operation_id: uuid.UUID, actor: str
) -> LicenseOperation:
    """Queue an incomplete operation again. The runner skips the steps that already finished."""
    # Of two simultaneous retries, the second one waits here and finds it queued.
    await lock_tenant(session, tenant_id)
    operation = await get_operation(session, tenant_id=tenant_id, operation_id=operation_id)
    await session.refresh(operation)
    rejection: ConflictError | None = None
    if operation.status == LicenseOperationStatus.SUCCEEDED:
        rejection = ConflictError(
            code=ErrorCode.LICENSE_OPERATION_NOT_RETRYABLE,
            detail="The license operation already finished",
        )
    elif operation.status != LicenseOperationStatus.INCOMPLETE:
        rejection = unfinished_error(operation)
    else:
        operation.status = LicenseOperationStatus.QUEUED
        operation.last_requested_by = actor
    record_audit(
        session,
        tenant_id=tenant_id,
        operation_id=operation_id,
        action=LicenseAuditAction(operation.action.value),
        outcome=(
            LicenseAuditOutcome.REJECTED if rejection else LicenseAuditOutcome.REQUESTED
        ),
        actor=actor,
        reason=operation.reason,
        error_code=rejection.code if rejection else None,
    )
    await session.commit()
    if rejection is not None:
        raise rejection
    return operation


async def resend_abandoned_operations(
    session: AsyncSession, *, enqueue: Callable[[uuid.UUID], None]
) -> list[uuid.UUID]:
    """Queue again what nobody seems to be running.

    If a slow worker was still running one, the second message waits for the lock of the tenant
    and then finds nothing to do.
    """
    now = utcnow()
    result = await session.execute(
        select(LicenseOperation)
        .where(
            LicenseOperation.status.in_(
                [LicenseOperationStatus.QUEUED, LicenseOperationStatus.RUNNING]
            ),
            LicenseOperation.updated_at < now - ABANDONED_AFTER,
        )
        .with_for_update(skip_locked=True)
    )
    resent = []
    for operation in result.scalars():
        enqueue(operation.id)
        operation.updated_at = now  # Gives the new message the same time to arrive.
        resent.append(operation.id)
    # Only now: if the queue is down, the next run finds them again.
    await session.commit()
    return resent


async def get_operation(
    session: AsyncSession, *, tenant_id: uuid.UUID, operation_id: uuid.UUID
) -> LicenseOperation:
    operation = await session.get(LicenseOperation, operation_id)
    if operation is None or operation.tenant_id != tenant_id:
        raise NotFoundError(
            code=ErrorCode.LICENSE_OPERATION_NOT_FOUND, detail="License operation not found"
        )
    return operation
