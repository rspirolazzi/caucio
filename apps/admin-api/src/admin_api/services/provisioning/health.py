from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.domain.provisioning import HealthComponent, HealthStatus, TenantHealthCheck
from admin_api.integrations.protocols import HealthResult


async def record_health_results(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
    results: list[HealthResult],
) -> list[TenantHealthCheck]:
    checks: list[TenantHealthCheck] = []
    for result in results:
        component = HealthComponent(result.component)
        check = TenantHealthCheck(
            tenant_id=tenant_id,
            attempt_id=attempt_id,
            component=component,
            status=HealthStatus.HEALTHY if result.healthy else HealthStatus.UNHEALTHY,
            latency_ms=result.latency_ms,
            error_code=result.error_code,
        )
        session.add(check)
        checks.append(check)
    await session.flush()
    return checks
