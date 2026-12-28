from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.logging import get_logger
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.tenant_users import MAX_PANEL_USERS, PanelUser, PanelUserList
from admin_api.services.ingestion.order_states import medusa_context
from admin_api.services.provisioning.queries import get_tenant_or_404
from admin_api.services.tenants.instance import instance_error
from admin_api.services.tenants.status import ensure_provisioned

logger = get_logger(__name__)


async def list_tenant_users(
    session: AsyncSession, *, tenant_id: uuid.UUID, stack: Any
) -> PanelUserList:
    """Read from the instance of the tenant, which is the only one that keeps them."""
    ensure_provisioned(await get_tenant_or_404(session, tenant_id))
    try:
        instance, token = await medusa_context(session, tenant_id, stack)
        users = await stack.medusa.list_panel_users(instance, internal_token=token)
    except IntegrationError as exc:
        logger.warning("panel_users_read_failed", tenant_id=str(tenant_id), error_code=exc.code)
        raise instance_error(exc) from exc
    return PanelUserList(
        limit=MAX_PANEL_USERS, items=[PanelUser.model_validate(user) for user in users]
    )
