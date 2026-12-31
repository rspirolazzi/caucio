from __future__ import annotations

import uuid

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from admin_api.core.errors import ErrorCode, NotFoundError
from admin_api.domain.channels import Channel
from admin_api.domain.connections import ChannelConnection
from admin_api.domain.ingestion import ChannelSourceConfig
from admin_api.domain.provisioning import (
    CleanupStatus,
    HealthComponent,
    ProvisioningAttempt,
    ProvisioningStep,
    ResourceStatus,
    ResourceType,
    TenantHealthCheck,
    TenantResource,
)
from admin_api.domain.tenant import Tenant
from admin_api.schemas.tenants import (
    ChannelConnectionState,
    ChannelState,
    CleanupInfo,
    ComponentReferences,
    HealthCheck,
    ProvisioningAttemptDetail,
    ProvisioningAttemptList,
    ProvisioningAttemptSummary,
    ProvisioningResource,
    TenantDetail,
    TenantSummary,
)
from admin_api.schemas.tenants import ProvisioningStep as ProvisioningStepSchema
from admin_api.services.provisioning.intake import latest_attempt


async def get_tenant_or_404(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    result = await session.execute(
        select(Tenant).options(selectinload(Tenant.channels)).where(Tenant.id == tenant_id)
    )
    tenant = result.scalars().first()
    if tenant is None:
        raise NotFoundError(code=ErrorCode.TENANT_NOT_FOUND, detail="Tenant not found")
    return tenant


def _attempt_summary(attempt: ProvisioningAttempt) -> ProvisioningAttemptSummary:
    return ProvisioningAttemptSummary(
        attempt_id=str(attempt.id),
        tenant_id=str(attempt.tenant_id),
        status=attempt.status.value,
        cleanup_status=attempt.cleanup_status.value,
        current_step=attempt.current_step,
        failed_step=attempt.failed_step,
        error_code=attempt.error_code,
        error_message=attempt.error_message,
        created_at=attempt.created_at,
        started_at=attempt.started_at,
        finished_at=attempt.finished_at,
        cleanup_started_at=attempt.cleanup_started_at,
        cleanup_finished_at=attempt.cleanup_finished_at,
    )


def health_check_view(check: TenantHealthCheck) -> HealthCheck:
    return HealthCheck(
        component=check.component.value,
        status=check.status.value,
        checked_at=check.checked_at,
        latency_ms=check.latency_ms,
        error_code=check.error_code,
    )


async def _source_config_map(
    session: AsyncSession, tenant_id: uuid.UUID
) -> dict[Channel, ChannelSourceConfig]:
    result = await session.execute(
        select(ChannelSourceConfig).where(ChannelSourceConfig.tenant_id == tenant_id)
    )
    return {config.channel: config for config in result.scalars().all()}


async def _connection_map(
    session: AsyncSession, tenant_id: uuid.UUID
) -> dict[Channel, ChannelConnection]:
    result = await session.scalars(
        select(ChannelConnection).where(ChannelConnection.tenant_id == tenant_id)
    )
    return {connection.channel: connection for connection in result}


def _connection_state(connection: ChannelConnection | None) -> ChannelConnectionState | None:
    if connection is None:
        return None
    return ChannelConnectionState(
        environment=connection.environment,
        status=connection.status,
        error_code=connection.error_code,
    )


def _tenant_summary(
    tenant: Tenant,
    attempt: ProvisioningAttempt | None,
    configs: dict[Channel, ChannelSourceConfig],
    connections: dict[Channel, ChannelConnection],
) -> TenantSummary:
    return TenantSummary(
        tenant_id=str(tenant.id),
        name=tenant.name,
        slug=tenant.slug,
        country_code=tenant.country_code,
        plan_code=tenant.plan_code,
        status=tenant.status,
        channels=[
            ChannelState(
                channel=channel.channel,
                credential_status=channel.credential_status,
                webhook_url=(
                    configs[channel.channel].public_url
                    if channel.channel in configs
                    else None
                ),
                ingestion_status=(
                    configs[channel.channel].status
                    if channel.channel in configs
                    else None
                ),
                template_version=(
                    configs[channel.channel].template_version
                    if channel.channel in configs
                    else None
                ),
                connection=_connection_state(connections.get(channel.channel)),
            )
            for channel in tenant.channels
        ],
        created_at=tenant.created_at,
        updated_at=tenant.updated_at,
        current_attempt=_attempt_summary(attempt) if attempt is not None else None,
    )


async def _resources_for_attempt(
    session: AsyncSession, tenant_id: uuid.UUID, attempt_id: uuid.UUID | None
) -> list[TenantResource]:
    if attempt_id is None:
        return []
    result = await session.execute(
        select(TenantResource)
        .where(
            TenantResource.tenant_id == tenant_id,
            TenantResource.attempt_id == attempt_id,
        )
        .order_by(TenantResource.created_at.asc())
    )
    return list(result.scalars().all())


def _references(resources: list[TenantResource]) -> ComponentReferences:
    by_type: dict[str, TenantResource] = {}
    for resource in resources:
        if resource.status in {ResourceStatus.DELETED, ResourceStatus.DELETE_FAILED}:
            continue
        by_type.setdefault(resource.resource_type, resource)

    def external(resource_type: str) -> str | None:
        resource = by_type.get(resource_type)
        return resource.external_id if resource else None

    redis_resource = by_type.get(ResourceType.REDIS_INDEX)
    redis_index: int | None = None
    if redis_resource and redis_resource.external_id:
        try:
            redis_index = int(redis_resource.external_id)
        except ValueError:
            redis_index = None
    database_resource = by_type.get(ResourceType.TENANT_DB)
    database_name = None
    if database_resource is not None:
        database_name = database_resource.external_id or database_resource.resource_metadata.get(
            "database_name"
        )

    return ComponentReferences(
        keygate_customer_id=external(ResourceType.KEYGATE_CUSTOMER),
        keygate_license_id=external(ResourceType.KEYGATE_LICENSE),
        convoy_project_id=external(ResourceType.CONVOY_PROJECT),
        n8n_credential_id=external(ResourceType.N8N_CREDENTIAL),
        medusa_instance_id=external(ResourceType.MEDUSA_INSTANCE),
        medusa_database_name=database_name,
        redis_db_index=redis_index,
    )


async def _last_health_checks(session: AsyncSession, tenant_id: uuid.UUID) -> list[HealthCheck]:
    """The last one of each component. The older ones stay in the table and are not read."""
    order = (
        func.row_number()
        .over(
            partition_by=TenantHealthCheck.component,
            order_by=(TenantHealthCheck.checked_at.desc(), TenantHealthCheck.id.desc()),
        )
        .label("position")
    )
    ranked = (
        select(TenantHealthCheck.id, order)
        .where(TenantHealthCheck.tenant_id == tenant_id)
        .subquery()
    )
    result = await session.scalars(
        select(TenantHealthCheck).join(
            ranked, and_(ranked.c.id == TenantHealthCheck.id, ranked.c.position == 1)
        )
    )
    checks = {check.component: check for check in result}
    return [health_check_view(checks[item]) for item in HealthComponent if item in checks]


async def load_tenant_summary(session: AsyncSession, tenant_id: uuid.UUID) -> TenantSummary:
    tenant = await get_tenant_or_404(session, tenant_id)
    attempt = await latest_attempt(session, tenant_id)
    return _tenant_summary(
        tenant,
        attempt,
        await _source_config_map(session, tenant_id),
        await _connection_map(session, tenant_id),
    )


async def load_tenant_detail(session: AsyncSession, tenant_id: uuid.UUID) -> TenantDetail:
    tenant = await get_tenant_or_404(session, tenant_id)
    attempt = await latest_attempt(session, tenant_id)
    resources = await _resources_for_attempt(session, tenant_id, attempt.id if attempt else None)
    base = _tenant_summary(
        tenant,
        attempt,
        await _source_config_map(session, tenant_id),
        await _connection_map(session, tenant_id),
    )
    return TenantDetail(
        **base.model_dump(),
        component_references=_references(resources),
        health=await _last_health_checks(session, tenant_id),
    )


async def load_attempt_summary(
    session: AsyncSession, tenant_id: uuid.UUID, attempt_id: uuid.UUID
) -> ProvisioningAttemptSummary:
    result = await session.execute(
        select(ProvisioningAttempt).where(
            ProvisioningAttempt.id == attempt_id,
            ProvisioningAttempt.tenant_id == tenant_id,
        )
    )
    attempt = result.scalars().first()
    if attempt is None:
        raise NotFoundError(code=ErrorCode.ATTEMPT_NOT_FOUND, detail="Provisioning attempt not found")
    return _attempt_summary(attempt)


async def load_attempt_detail(
    session: AsyncSession, tenant_id: uuid.UUID, attempt_id: uuid.UUID
) -> ProvisioningAttemptDetail:
    result = await session.execute(
        select(ProvisioningAttempt).where(
            ProvisioningAttempt.id == attempt_id,
            ProvisioningAttempt.tenant_id == tenant_id,
        )
    )
    attempt = result.scalars().first()
    if attempt is None:
        raise NotFoundError(code=ErrorCode.ATTEMPT_NOT_FOUND, detail="Provisioning attempt not found")

    step_rows = await session.execute(
        select(ProvisioningStep)
        .where(ProvisioningStep.attempt_id == attempt_id)
        .order_by(ProvisioningStep.step_order.asc())
    )
    steps = [
        ProvisioningStepSchema(
            step_key=step.step_key,
            step_order=step.step_order,
            status=step.status.value,
            started_at=step.started_at,
            finished_at=step.finished_at,
            error_code=step.error_code,
            error_message=step.error_message,
            attempts=step.attempts,
        )
        for step in step_rows.scalars().all()
    ]

    resource_rows = await _resources_for_attempt(session, tenant_id, attempt_id)
    resources = [
        ProvisioningResource(
            resource_type=resource.resource_type,
            resource_key=resource.resource_key,
            external_id=resource.external_id,
            status=resource.status.value,
            metadata=resource.resource_metadata or {},
        )
        for resource in resource_rows
    ]

    health_rows = await session.execute(
        select(TenantHealthCheck)
        .where(TenantHealthCheck.attempt_id == attempt_id)
        .order_by(TenantHealthCheck.checked_at.asc())
    )
    health_checks = [health_check_view(check) for check in health_rows.scalars()]

    summary = _attempt_summary(attempt)
    return ProvisioningAttemptDetail(
        **summary.model_dump(),
        cleanup=CleanupInfo(
            status=attempt.cleanup_status.value,
            retryable=attempt.cleanup_status == CleanupStatus.FAILED,
            started_at=attempt.cleanup_started_at,
            finished_at=attempt.cleanup_finished_at,
        ),
        steps=steps,
        resources=resources,
        health_checks=health_checks,
    )


async def list_attempts(
    session: AsyncSession, tenant_id: uuid.UUID
) -> ProvisioningAttemptList:
    await get_tenant_or_404(session, tenant_id)
    result = await session.execute(
        select(ProvisioningAttempt)
        .where(ProvisioningAttempt.tenant_id == tenant_id)
        .order_by(ProvisioningAttempt.created_at.desc())
    )
    return ProvisioningAttemptList(
        items=[_attempt_summary(attempt) for attempt in result.scalars().all()]
    )
