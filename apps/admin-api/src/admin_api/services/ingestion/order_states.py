from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.integrations.protocols import ExternalRef, IntegrationError
from admin_api.services.ingestion.delivery_queries import _medusa_instance


async def _medusa_context(
    session: AsyncSession, tenant_id: uuid.UUID, stack: Any
) -> tuple[ExternalRef, str | None]:
    resource, secret = await _medusa_instance(session, tenant_id)
    token: str | None = None
    if secret is not None:
        try:
            token = await stack.secret_store.read(secret.store_reference)
        except IntegrationError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE",
                "The tenant Medusa token could not be resolved",
                transient=True,
            ) from exc
    return ExternalRef(str(resource.external_id)), token


async def get_order_state_catalog(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    version: int | None,
    stack: Any,
) -> dict[str, Any]:
    instance, token = await _medusa_context(session, tenant_id, stack)
    return await stack.medusa.get_order_state_catalog(
        instance, version=version, internal_token=token
    )


async def list_order_state_versions(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    stack: Any,
) -> dict[str, Any]:
    instance, token = await _medusa_context(session, tenant_id, stack)
    return await stack.medusa.list_order_state_versions(
        instance, internal_token=token
    )


async def create_order_state_catalog(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    payload: dict[str, Any],
    stack: Any,
) -> dict[str, Any]:
    instance, token = await _medusa_context(session, tenant_id, stack)
    return await stack.medusa.create_order_state_catalog(
        instance, payload, internal_token=token
    )
