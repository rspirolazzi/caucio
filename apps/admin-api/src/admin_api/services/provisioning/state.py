from __future__ import annotations

import secrets
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.domain.channels import Channel
from admin_api.domain.provisioning import (
    ResourceStatus,
    SecretReference,
    TenantResource,
)
from admin_api.integrations.protocols import IntegrationError, SecretRef, SecretStore


def endpoint_secret_name(channel: Channel) -> str:
    return f"convoy_endpoint_secret:{channel.value}"


async def get_resource(
    session: AsyncSession,
    *,
    attempt_id: uuid.UUID,
    resource_type: str,
    resource_key: str,
) -> TenantResource | None:
    result = await session.execute(
        select(TenantResource).where(
            TenantResource.attempt_id == attempt_id,
            TenantResource.resource_type == resource_type,
            TenantResource.resource_key == resource_key,
        )
    )
    return result.scalars().first()


async def get_resource_by_type(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
    resource_type: str,
) -> TenantResource | None:
    result = await session.execute(
        select(TenantResource).where(
            TenantResource.tenant_id == tenant_id,
            TenantResource.attempt_id == attempt_id,
            TenantResource.resource_type == resource_type,
        )
    )
    return result.scalars().first()


async def upsert_resource(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
    resource_type: str,
    resource_key: str,
    external_id: str | None = None,
    status: ResourceStatus = ResourceStatus.READY,
    metadata: dict[str, Any] | None = None,
) -> TenantResource:
    resource = await get_resource(
        session,
        attempt_id=attempt_id,
        resource_type=resource_type,
        resource_key=resource_key,
    )
    if resource is None:
        resource = TenantResource(
            tenant_id=tenant_id,
            attempt_id=attempt_id,
            resource_type=resource_type,
            resource_key=resource_key,
        )
        session.add(resource)
    resource.external_id = external_id
    resource.status = status
    resource.resource_metadata = metadata or {}
    await session.flush()
    return resource


async def get_secret_reference(
    session: AsyncSession,
    *,
    attempt_id: uuid.UUID,
    secret_name: str,
) -> SecretReference | None:
    result = await session.execute(
        select(SecretReference).where(
            SecretReference.attempt_id == attempt_id,
            SecretReference.secret_name == secret_name,
        )
    )
    return result.scalars().first()


async def ensure_secret(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
    secret_store: SecretStore,
    secret_name: str,
    value: str | None = None,
) -> SecretRef:
    existing = await get_secret_reference(
        session, attempt_id=attempt_id, secret_name=secret_name
    )
    current_value = value
    if current_value is None:
        if existing is not None:
            try:
                current_value = await secret_store.read(existing.store_reference)
                return SecretRef(
                    name=existing.secret_name,
                    store_reference=existing.store_reference,
                    version=existing.version,
                )
            except IntegrationError:
                current_value = secrets.token_urlsafe(32)
        else:
            current_value = secrets.token_urlsafe(32)

    ref = await secret_store.put(secret_name, current_value)
    if existing is None:
        existing = SecretReference(
            tenant_id=tenant_id,
            attempt_id=attempt_id,
            secret_name=secret_name,
            store_reference=ref.store_reference,
            version=ref.version,
            status="active",
        )
        session.add(existing)
    else:
        existing.store_reference = ref.store_reference
        existing.version = ref.version
        existing.status = "active"
    await session.flush()
    return ref
