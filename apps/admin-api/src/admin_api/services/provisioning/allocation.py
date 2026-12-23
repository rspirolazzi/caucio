from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import Settings
from admin_api.domain.provisioning import ResourceStatus, ResourceType, TenantResource
from admin_api.integrations.protocols import IntegrationError


async def allocate_redis_index(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
    settings: Settings,
) -> int:
    existing_result = await session.execute(
        select(TenantResource).where(
            TenantResource.tenant_id == tenant_id,
            TenantResource.resource_type == ResourceType.REDIS_INDEX,
            TenantResource.status.in_([ResourceStatus.CREATING, ResourceStatus.READY]),
        )
    )
    existing = existing_result.scalars().first()
    if existing is not None and existing.external_id:
        return int(existing.external_id)

    used_result = await session.execute(
        select(TenantResource.external_id).where(
            TenantResource.resource_type == ResourceType.REDIS_INDEX,
            TenantResource.status.in_([ResourceStatus.CREATING, ResourceStatus.READY]),
        )
    )
    used = {int(value) for value in used_result.scalars().all() if value and value.isdigit()}
    index = next(
        (
            candidate
            for candidate in range(settings.redis_db_index_min, settings.redis_db_index_max + 1)
            if candidate not in used
        ),
        None,
    )
    if index is None:
        raise IntegrationError(
            "REDIS_CAPACITY_EXHAUSTED",
            "No Redis DB index is available for the tenant",
        )
    session.add(
        TenantResource(
            tenant_id=tenant_id,
            attempt_id=attempt_id,
            resource_type=ResourceType.REDIS_INDEX,
            resource_key="redis_db_index",
            external_id=str(index),
            status=ResourceStatus.READY,
            resource_metadata={"db_index": index},
        )
    )
    await session.flush()
    return index
