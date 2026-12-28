from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import ValidationAppError
from admin_api.core.logging import get_logger
from admin_api.db.base import utcnow
from admin_api.domain.licensing import LicenseAuditLog
from admin_api.domain.provisioning import ResourceType
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import IntegrationError, LicenseState
from admin_api.schemas.licensing import (
    LicenseAuditEntry,
    LicenseAuditPage,
    LicenseMismatch,
    LicenseOperationView,
    LicenseReading,
    TenantLicenseView,
)
from admin_api.services.licensing.operations import TRANSITIONAL, current_operation
from admin_api.services.licensing.resources import count_enabled_sources, tenant_resource
from admin_api.services.provisioning.queries import get_tenant_or_404

logger = get_logger(__name__)

_KNOWN = {"active", "suspended", "revoked", "expired", "canceled"}


def _mismatches(tenant: Tenant, state: LicenseState | None) -> list[LicenseMismatch]:
    if tenant.status not in {TenantStatus.ACTIVE, TenantStatus.SUSPENDED, *TRANSITIONAL}:
        return []
    if state is None:
        return ["license_missing"]
    found: list[LicenseMismatch] = []
    if (tenant.status == TenantStatus.ACTIVE and not state.usable) or (
        tenant.status == TenantStatus.SUSPENDED and state.status != "suspended"
    ):
        found.append("license_status")
    if state.plan_code != tenant.plan_code:
        found.append("license_plan")
    return found


async def load_license(
    session: AsyncSession, *, tenant_id: uuid.UUID, stack: Any
) -> TenantLicenseView:
    """Compare with Keygate and correct nothing. It also answers if Keygate does not."""
    tenant = await get_tenant_or_404(session, tenant_id)
    license_ref = await tenant_resource(session, tenant_id, ResourceType.KEYGATE_LICENSE)
    state: LicenseState | None = None
    status: Any = "missing"
    mismatches: list[LicenseMismatch] = []
    try:
        if license_ref is not None:
            state = await stack.keygate.get_license(license_ref)
        mismatches = _mismatches(tenant, state)
        if state is not None:
            status = state.status if state.status in _KNOWN else "other"
    except IntegrationError as exc:
        status = "unavailable"
        logger.warning("license_read_failed", tenant_id=str(tenant_id), error_code=exc.code)
    operation = await current_operation(session, tenant_id)
    return TenantLicenseView(
        tenant_id=tenant.id,
        tenant_status=tenant.status,
        plan_code=tenant.plan_code,
        max_sources=state.max_sources if state is not None else tenant.max_sources,
        enabled_sources=await count_enabled_sources(session, tenant_id),
        license=LicenseReading(
            status=status,
            plan_code=state.plan_code if state is not None else None,
            checked_at=utcnow(),
        ),
        mismatches=mismatches,
        current_operation=LicenseOperationView.model_validate(operation) if operation else None,
    )


async def load_license_audit(
    session: AsyncSession, *, tenant_id: uuid.UUID, cursor: uuid.UUID | None, limit: int
) -> LicenseAuditPage:
    """From newest to oldest. The cursor is the last entry of the previous page."""
    await get_tenant_or_404(session, tenant_id)
    query = select(LicenseAuditLog).where(LicenseAuditLog.tenant_id == tenant_id)
    if cursor is not None:
        # Entries are never deleted, so a cursor stays valid. New ones do not move the pages.
        last = await session.get(LicenseAuditLog, cursor)
        if last is None or last.tenant_id != tenant_id:
            raise ValidationAppError("The cursor is not valid")
        query = query.where(
            or_(
                LicenseAuditLog.occurred_at < last.occurred_at,
                and_(
                    LicenseAuditLog.occurred_at == last.occurred_at,
                    LicenseAuditLog.id < last.id,
                ),
            )
        )
    result = await session.execute(
        query.order_by(LicenseAuditLog.occurred_at.desc(), LicenseAuditLog.id.desc()).limit(
            limit + 1
        )
    )
    rows = list(result.scalars())
    page = rows[:limit]
    return LicenseAuditPage(
        items=[LicenseAuditEntry.model_validate(row) for row in page],
        next_cursor=str(page[-1].id) if len(rows) > limit else None,
    )
