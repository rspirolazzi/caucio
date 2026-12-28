from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import ErrorCode, NotFoundError
from admin_api.domain.provisioning import ResourceType
from admin_api.schemas.tenants import HealthCheckList
from admin_api.services.ingestion.reconciliation import tenant_context
from admin_api.services.licensing.resources import tenant_resource
from admin_api.services.provisioning.health import record_health_results
from admin_api.services.provisioning.intake import latest_attempt
from admin_api.services.provisioning.queries import get_tenant_or_404, health_check_view
from admin_api.services.tenants.status import ensure_provisioned


async def check_tenant_health(
    session: AsyncSession, *, tenant_id: uuid.UUID, stack: Any
) -> HealthCheckList:
    """Ask every component now. It keeps the answers and changes nothing in the tenant."""
    tenant = await get_tenant_or_404(session, tenant_id)
    ensure_provisioned(tenant)
    attempt = await latest_attempt(session, tenant_id)
    if attempt is None:
        raise NotFoundError(code=ErrorCode.ATTEMPT_NOT_FOUND, detail="Provisioning attempt not found")
    medusa = await tenant_resource(session, tenant_id, ResourceType.MEDUSA_INSTANCE)
    context = tenant_context(tenant, attempt)
    # A component that is down takes seconds to say so: no connection is held meanwhile.
    await session.commit()
    results = await stack.health_probe.check_all(context, medusa)
    checks = await record_health_results(
        session, tenant_id=context.tenant_id, attempt_id=context.attempt_id, results=results
    )
    await session.commit()
    return HealthCheckList(items=[health_check_view(check) for check in checks])
