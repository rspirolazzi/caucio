from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import AppError, ConflictError, ErrorCode
from admin_api.core.logging import get_logger
from admin_api.domain.licensing import LicenseAuditAction, LicenseAuditOutcome
from admin_api.domain.provisioning import ResourceType
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.licensing.audit import record_audit
from admin_api.services.licensing.operations import (
    TRANSITIONAL,
    current_operation,
    lock_tenant,
    unfinished_error,
)
from admin_api.services.licensing.plans import ensure_within_limit, read_plan
from admin_api.services.licensing.resources import count_enabled_sources, tenant_resource

logger = get_logger(__name__)


def _license_missing() -> ConflictError:
    return ConflictError(
        code=ErrorCode.LICENSE_MISSING, detail="The license of this tenant is not in Keygate"
    )


async def _apply(
    session: AsyncSession,
    *,
    tenant: Tenant,
    plan_code: str,
    expected_plan_code: str | None,
    stack: Any,
) -> bool:
    """False if both the tenant and its license already had the plan."""
    if tenant.status in TRANSITIONAL:
        raise unfinished_error(await current_operation(session, tenant.id))
    if tenant.status not in {TenantStatus.ACTIVE, TenantStatus.SUSPENDED}:
        raise ConflictError(
            code=ErrorCode.INVALID_TENANT_STATUS,
            detail=f"A tenant in status {tenant.status.value} does not accept: change_plan",
        )
    # Repeating a change that was already made is not a conflict.
    if expected_plan_code is not None and tenant.plan_code not in {expected_plan_code, plan_code}:
        raise ConflictError(
            code=ErrorCode.STALE_DATA, detail="The plan changed after the operator read it"
        )
    license_ref = await tenant_resource(session, tenant.id, ResourceType.KEYGATE_LICENSE)
    if license_ref is None:
        raise _license_missing()
    try:
        state = await stack.keygate.get_license(license_ref)
        if state is None:
            raise _license_missing()
        if state.status == "revoked":
            raise ConflictError(
                code=ErrorCode.LICENSE_REVOKED, detail="The license of this tenant is revoked"
            )
        if tenant.plan_code == plan_code == state.plan_code:
            return False
        plan, limit = await read_plan(stack, plan_code)
        ensure_within_limit(
            limit=limit, requested=await count_enabled_sources(session, tenant.id)
        )
        await stack.keygate.change_plan(license_ref, plan)
    except IntegrationError as exc:
        if exc.code == "KEYGATE_LICENSE_NOT_FOUND":
            raise _license_missing() from exc
        logger.warning("plan_change_failed", tenant_id=str(tenant.id), error_code=exc.code)
        # After a timeout Keygate may have applied it. Repeating the request corrects that.
        raise AppError(
            status_code=503,
            code=ErrorCode.LICENSE_SERVICE_UNAVAILABLE,
            detail="The license service did not confirm the change; repeat the request",
        ) from exc
    tenant.plan_code = plan_code
    tenant.max_sources = limit
    return True


async def change_tenant_plan(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    plan_code: str,
    actor: str,
    stack: Any,
    expected_plan_code: str | None = None,
) -> None:
    """Change the plan in Keygate and here. It never disables channels.

    The row of the tenant stays locked during the calls, so no channel is enabled meanwhile.
    """
    tenant = await lock_tenant(session, tenant_id)
    from_plan = tenant.plan_code
    error: AppError | None = None
    changed = False
    try:
        changed = await _apply(
            session,
            tenant=tenant,
            plan_code=plan_code,
            expected_plan_code=expected_plan_code,
            stack=stack,
        )
    except AppError as exc:
        error = exc
    if changed or error is not None:
        outcome = LicenseAuditOutcome.SUCCEEDED
        if error is not None:
            outcome = (
                LicenseAuditOutcome.FAILED
                if error.status_code >= 500
                else LicenseAuditOutcome.REJECTED
            )
        exceeded = error is not None and error.code == ErrorCode.PLAN_SOURCE_LIMIT_EXCEEDED
        record_audit(
            session,
            tenant_id=tenant_id,
            action=LicenseAuditAction.CHANGE_PLAN,
            outcome=outcome,
            actor=actor,
            from_plan=from_plan,
            to_plan=plan_code,
            error_code=error.code if error is not None else None,
            excess_sources=error.errors[0]["excess"] if error is not None and exceeded else None,
        )
    # Also without changes, to release the row before the license is read for the answer.
    await session.commit()
    if error is not None:
        raise error
