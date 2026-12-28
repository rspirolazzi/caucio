from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import ConflictError, ErrorCode
from admin_api.core.logging import get_logger
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.tenants import TenantName
from admin_api.services.ingestion.order_states import medusa_context
from admin_api.services.licensing.operations import lock_tenant
from admin_api.services.tenants.instance import instance_error
from admin_api.services.tenants.status import ensure_provisioned

logger = get_logger(__name__)


async def rename_tenant(
    session: AsyncSession, *, tenant_id: uuid.UUID, name: str, expected_name: str, stack: Any
) -> TenantName:
    """Change the visible name. The public identifier stays as it is.

    The row stays locked meanwhile, so that two changes cannot leave a name in each place.
    """
    tenant = await lock_tenant(session, tenant_id)
    ensure_provisioned(tenant)
    # Repeating a change that was already made is not a conflict.
    if tenant.name not in {expected_name, name}:
        raise ConflictError(
            code=ErrorCode.STALE_DATA, detail="The name changed after the operator read it"
        )
    try:
        # First and always, also with the same name: a change that failed halfway may have
        # left another one there.
        instance, token = await medusa_context(session, tenant_id, stack)
        await stack.medusa.set_merchant_name(instance, name, internal_token=token)
    except IntegrationError as exc:
        logger.warning("tenant_rename_failed", tenant_id=str(tenant_id), error_code=exc.code)
        raise instance_error(exc) from exc
    tenant.name = name
    await session.commit()
    return TenantName(tenant_id=tenant_id, name=name, slug=tenant.slug)
