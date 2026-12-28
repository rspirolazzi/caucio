from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.domain.licensing import LicenseAuditAction, LicenseAuditLog, LicenseAuditOutcome


def record_audit(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    action: LicenseAuditAction,
    outcome: LicenseAuditOutcome,
    actor: str,
    operation_id: uuid.UUID | None = None,
    reason: str | None = None,
    from_plan: str | None = None,
    to_plan: str | None = None,
    failed_steps: list[str] | None = None,
    error_code: str | None = None,
    excess_sources: int | None = None,
) -> None:
    """Add an entry to the caller's transaction.

    The details are separate parameters so that nothing else, for example a license key or the
    text of an external error, can end up in the log.
    """
    details = {
        "from_plan": from_plan,
        "to_plan": to_plan,
        "failed_steps": failed_steps,
        "error_code": error_code,
        "excess_sources": excess_sources,
    }
    session.add(
        LicenseAuditLog(
            tenant_id=tenant_id,
            operation_id=operation_id,
            action=action,
            outcome=outcome,
            actor=actor,
            reason=reason,
            details={key: value for key, value in details.items() if value is not None},
        )
    )
