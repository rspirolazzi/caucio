from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import get_settings
from admin_api.core.logging import get_logger
from admin_api.core.metrics import CLEANUP_ATTEMPTS
from admin_api.db.base import utcnow
from admin_api.domain.ingestion import ChannelSourceConfig
from admin_api.domain.licensing import LicenseAuditAction, LicenseAuditOutcome
from admin_api.domain.provisioning import (
    AttemptStatus,
    CleanupStatus,
    ProvisioningAttempt,
    ResourceStatus,
    ResourceType,
    SecretReference,
    TenantResource,
)
from admin_api.domain.tenant import Tenant
from admin_api.integrations.protocols import ExternalRef, IntegrationError
from admin_api.services.connections.connect import channel_clients, disconnect_everything
from admin_api.services.licensing.audit import record_audit
from admin_api.services.notifications.lifecycle import unregister_tenant

logger = get_logger(__name__)

ACTIVE_RESOURCE_STATUSES = {
    ResourceStatus.CREATING,
    ResourceStatus.READY,
    ResourceStatus.DELETING,
    ResourceStatus.DELETE_FAILED,
}


def _ref(resource: TenantResource) -> ExternalRef | None:
    if not resource.external_id:
        return None
    return ExternalRef(resource.external_id, dict(resource.resource_metadata or {}))


def _audit_revocation(
    session: AsyncSession,
    attempt: ProvisioningAttempt,
    outcome: LicenseAuditOutcome,
    error_code: str | None = None,
) -> None:
    record_audit(
        session,
        tenant_id=attempt.tenant_id,
        action=LicenseAuditAction.REVOKE,
        outcome=outcome,
        actor=attempt.triggered_by or "unknown",
        error_code=error_code,
    )


async def _resources(session: AsyncSession, attempt_id: uuid.UUID) -> list[TenantResource]:
    result = await session.execute(
        select(TenantResource)
        .where(TenantResource.attempt_id == attempt_id)
        .order_by(TenantResource.created_at.asc())
    )
    return list(result.scalars().all())


async def _delete_secrets(
    session: AsyncSession,
    *,
    attempt_id: uuid.UUID,
    stack: Any,
) -> list[str]:
    result = await session.execute(
        select(SecretReference).where(
            SecretReference.attempt_id == attempt_id,
            SecretReference.status == "active",
        )
    )
    errors: list[str] = []
    for secret in result.scalars().all():
        try:
            await stack.secret_store.delete(secret.store_reference)
            secret.status = "deleted"
        except IntegrationError as exc:
            errors.append(exc.code)
        except Exception as exc:  # noqa: BLE001
            errors.append(getattr(exc, "code", "SECRET_DELETE_FAILED"))
    await session.commit()
    return errors


async def cleanup_attempt(
    session: AsyncSession,
    *,
    attempt_id: uuid.UUID,
    stack: Any,
) -> bool:
    result = await session.execute(
        select(ProvisioningAttempt).where(ProvisioningAttempt.id == attempt_id)
    )
    attempt = result.scalars().first()
    if attempt is None:
        raise IntegrationError("ATTEMPT_NOT_FOUND", "Provisioning attempt not found")
    if attempt.status != AttemptStatus.FAILED:
        return True
    if attempt.cleanup_status in {CleanupStatus.NOT_REQUIRED, CleanupStatus.SUCCEEDED}:
        return True

    attempt.cleanup_status = CleanupStatus.RUNNING
    attempt.cleanup_started_at = attempt.cleanup_started_at or utcnow()
    attempt.cleanup_finished_at = None
    await session.commit()

    tenant = await session.get_one(Tenant, attempt.tenant_id)
    resources = await _resources(session, attempt_id)
    errors: list[str] = []

    panel_users = [
        resource
        for resource in resources
        if resource.resource_type == ResourceType.PANEL_USER
        and resource.status in ACTIVE_RESOURCE_STATUSES
    ]
    medusa_instances = [
        resource
        for resource in resources
        if resource.resource_type == ResourceType.MEDUSA_INSTANCE
        and resource.status in ACTIVE_RESOURCE_STATUSES
    ]
    databases = [
        resource
        for resource in resources
        if resource.resource_type == ResourceType.TENANT_DB
        and resource.status in ACTIVE_RESOURCE_STATUSES
    ]
    roles = [
        resource
        for resource in resources
        if resource.resource_type == ResourceType.TENANT_DB_ROLE
        and resource.status in ACTIVE_RESOURCE_STATUSES
    ]
    n8n_credentials = [
        resource
        for resource in resources
        if resource.resource_type == ResourceType.N8N_CREDENTIAL
        and resource.status in ACTIVE_RESOURCE_STATUSES
    ]
    convoy_projects = [
        resource
        for resource in resources
        if resource.resource_type == ResourceType.CONVOY_PROJECT
        and resource.status in ACTIVE_RESOURCE_STATUSES
    ]
    keygate_licenses = [
        resource
        for resource in resources
        if resource.resource_type == ResourceType.KEYGATE_LICENSE
        and resource.status in ACTIVE_RESOURCE_STATUSES
    ]
    keygate_customers = [
        resource
        for resource in resources
        if resource.resource_type == ResourceType.KEYGATE_CUSTOMER
        and resource.status in ACTIVE_RESOURCE_STATUSES
    ]

    if panel_users:
        try:
            instance_ref = (
                _ref(medusa_instances[0]) if medusa_instances else None
            )
            if instance_ref is not None:
                user_ids = [row.external_id for row in panel_users if row.external_id]
                await stack.medusa.delete_initial_users(instance_ref, user_ids)
            for resource in panel_users:
                resource.status = ResourceStatus.DELETED
        except IntegrationError as exc:
            errors.append(exc.code)
            for resource in panel_users:
                resource.status = ResourceStatus.DELETE_FAILED
        await session.commit()

    if medusa_instances:
        try:
            for resource in medusa_instances:
                ref = _ref(resource)
                if ref is not None:
                    await stack.medusa.delete_instance(ref)
                resource.status = ResourceStatus.DELETED
            for resource in resources:
                if resource.resource_type == ResourceType.PROXY_ROUTE:
                    resource.status = ResourceStatus.DELETED
        except IntegrationError as exc:
            errors.append(exc.code)
            for resource in medusa_instances:
                resource.status = ResourceStatus.DELETE_FAILED
        await session.commit()

    notifications = [
        resource
        for resource in resources
        if resource.resource_type == ResourceType.NOTIFICATIONS
        and resource.status in ACTIVE_RESOURCE_STATUSES
    ]
    for resource in notifications:
        try:
            await stack.traefik.delete_tracking_route(tenant.slug)
            await stack.traefik.delete_user_panel_route(tenant.slug)
            await unregister_tenant(session, tenant_id=attempt.tenant_id, novu=stack.novu)
            resource.status = ResourceStatus.DELETED
        except IntegrationError as exc:
            errors.append(exc.code)
            resource.status = ResourceStatus.DELETE_FAILED
        await session.commit()

    if databases:
        try:
            for resource in databases:
                if resource.external_id:
                    await stack.postgres_admin.delete_database(resource.external_id)
                resource.status = ResourceStatus.DELETED
        except IntegrationError as exc:
            errors.append(exc.code)
            for resource in databases:
                resource.status = ResourceStatus.DELETE_FAILED
        await session.commit()

    if roles:
        try:
            for resource in roles:
                if resource.external_id:
                    await stack.postgres_admin.delete_role(resource.external_id)
                resource.status = ResourceStatus.DELETED
        except IntegrationError as exc:
            errors.append(exc.code)
            for resource in roles:
                resource.status = ResourceStatus.DELETE_FAILED
        await session.commit()

    if n8n_credentials:
        try:
            await stack.n8n.delete_tenant(tenant.slug)
            for resource in n8n_credentials:
                resource.status = ResourceStatus.DELETED
            for resource in resources:
                if resource.resource_type == ResourceType.N8N_WORKFLOW:
                    resource.status = ResourceStatus.DELETED
        except IntegrationError as exc:
            errors.append(exc.code)
            for resource in n8n_credentials:
                resource.status = ResourceStatus.DELETE_FAILED
        await session.commit()

    if convoy_projects:
        try:
            for resource in convoy_projects:
                ref = _ref(resource)
                if ref is not None:
                    await stack.convoy.delete_tenant(ref, tenant.slug)
                resource.status = ResourceStatus.DELETED
            for resource in resources:
                if resource.resource_type in {
                    ResourceType.CONVOY_ENDPOINT,
                    ResourceType.CONVOY_SOURCE,
                    ResourceType.CONVOY_SUBSCRIPTION,
                }:
                    resource.status = ResourceStatus.DELETED
        except IntegrationError as exc:
            errors.append(exc.code)
            for resource in convoy_projects:
                resource.status = ResourceStatus.DELETE_FAILED
        await session.commit()

    for resource in keygate_licenses:
        try:
            ref = _ref(resource)
            if ref is not None:
                await stack.keygate.revoke_license(ref)
                _audit_revocation(session, attempt, LicenseAuditOutcome.SUCCEEDED)
            resource.status = ResourceStatus.DELETED
        except IntegrationError as exc:
            errors.append(exc.code)
            resource.status = ResourceStatus.DELETE_FAILED
            _audit_revocation(session, attempt, LicenseAuditOutcome.FAILED, exc.code)
    await session.commit()

    for resource in keygate_customers:
        try:
            ref = _ref(resource)
            if ref is not None:
                await stack.keygate.delete_customer(ref)
            resource.status = ResourceStatus.DELETED
        except IntegrationError as exc:
            errors.append(exc.code)
            resource.status = ResourceStatus.DELETE_FAILED
    await session.commit()

    async with channel_clients(get_settings(), stack.secret_store) as clients:
        errors.extend(
            await disconnect_everything(session, tenant_id=attempt.tenant_id, clients=clients)
        )
    await session.commit()

    source_configs = (
        await session.execute(
            select(ChannelSourceConfig).where(ChannelSourceConfig.tenant_id == attempt.tenant_id)
        )
    ).scalars().all()
    for config in source_configs:
        try:
            await stack.traefik.delete_route(config.route_name)
            if config.hmac_secret_ref:
                await stack.secret_store.delete(config.hmac_secret_ref)
            await session.delete(config)
        except IntegrationError as exc:
            errors.append(exc.code)
    await session.commit()

    for resource in resources:
        if resource.resource_type in {ResourceType.REDIS_INDEX, ResourceType.PROXY_ROUTE}:
            if resource.status in ACTIVE_RESOURCE_STATUSES:
                resource.status = ResourceStatus.DELETED
    await session.commit()

    errors.extend(await _delete_secrets(session, attempt_id=attempt_id, stack=stack))

    attempt.cleanup_status = CleanupStatus.SUCCEEDED if not errors else CleanupStatus.FAILED
    attempt.cleanup_finished_at = utcnow()
    attempt.current_step = None
    await session.commit()
    CLEANUP_ATTEMPTS.labels(status=attempt.cleanup_status.value).inc()
    logger.info(
        "provisioning_cleanup_finished",
        tenant_id=str(attempt.tenant_id),
        provisioning_id=str(attempt.id),
        cleanup_status=attempt.cleanup_status.value,
        error_count=len(errors),
    )
    return not errors
