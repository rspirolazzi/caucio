from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from admin_api.core.logging import get_logger
from admin_api.core.metrics import LICENSE_OPERATION_DURATION
from admin_api.db.base import utcnow
from admin_api.domain.ingestion import ChannelSourceConfig
from admin_api.domain.licensing import (
    LicenseAction,
    LicenseAuditAction,
    LicenseAuditOutcome,
    LicenseOperation,
    LicenseOperationStatus,
    LicenseStep,
    LicenseStepStatus,
)
from admin_api.domain.notifications import NotificationTenant
from admin_api.domain.provisioning import ResourceType
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import ExternalRef, IntegrationError, ProvisioningContext
from admin_api.services.ingestion.reconciliation import tenant_context
from admin_api.services.ingestion.source_config import publish_tenant_routes
from admin_api.services.licensing.audit import record_audit
from admin_api.services.licensing.locks import tenant_lock
from admin_api.services.licensing.operations import lock_tenant
from admin_api.services.licensing.resources import route_names, source_configs, tenant_resource
from admin_api.services.notifications.lifecycle import reactivate_tenant
from admin_api.services.provisioning.intake import latest_attempt
from admin_api.services.provisioning.state import get_secret_reference

logger = get_logger(__name__)

_Change = Callable[..., Awaitable[None]]
_RUNNABLE = {LicenseOperationStatus.QUEUED, LicenseOperationStatus.RUNNING}


@dataclass(frozen=True)
class _Services:
    """Everything the steps need, read before them. The steps do not use the database."""

    slug: str
    license: ExternalRef | None
    medusa: ExternalRef | None
    medusa_token_ref: str | None
    channels: list[ChannelSourceConfig]
    routes: list[str]
    notifications: bool
    context: ProvisioningContext | None


def _required(ref: ExternalRef | None, code: str) -> ExternalRef:
    if ref is None:
        raise IntegrationError(code, "The tenant has no such resource")
    return ref


async def _each(calls: list[Callable[[], Awaitable[None]]]) -> None:
    """Try them all, so that one failure does not leave the others uncut."""
    first_error: Exception | None = None
    for call in calls:
        try:
            await call()
        except Exception as exc:  # noqa: BLE001
            first_error = first_error or exc
    if first_error is not None:
        raise first_error


async def _suspend_license(stack: Any, services: _Services) -> None:
    await stack.keygate.suspend_license(_required(services.license, "KEYGATE_LICENSE_NOT_FOUND"))


async def _withdraw_routes(stack: Any, services: _Services) -> None:
    calls = [partial(stack.traefik.delete_route, name) for name in services.routes]
    await _each([*calls, partial(stack.traefik.delete_tracking_route, services.slug)])


async def _each_endpoint(change: _Change, services: _Services) -> None:
    await _each([
        partial(change, ExternalRef(item.convoy_project_id), item.endpoint_id)
        for item in services.channels
    ])


async def _pause_endpoints(stack: Any, services: _Services) -> None:
    await _each_endpoint(stack.convoy.pause_endpoint, services)


async def _each_workflow(change: _Change, services: _Services) -> None:
    await _each([partial(change, ExternalRef(item.n8n_workflow_id)) for item in services.channels])


async def _deactivate_workflows(stack: Any, services: _Services) -> None:
    await _each_workflow(stack.n8n.deactivate_workflow, services)


async def _set_suspended(stack: Any, services: _Services, *, suspended: bool) -> None:
    instance = _required(services.medusa, "MEDUSA_NOT_AVAILABLE")
    if services.medusa_token_ref is None:
        raise IntegrationError("MEDUSA_NOT_AVAILABLE", "The tenant has no internal token")
    token = await stack.secret_store.read(services.medusa_token_ref)
    await stack.medusa.set_suspended(instance, suspended, internal_token=token)


async def _reinstate_license(stack: Any, services: _Services) -> None:
    await stack.keygate.reinstate_license(_required(services.license, "KEYGATE_LICENSE_NOT_FOUND"))


async def _publish_routes(stack: Any, services: _Services) -> None:
    await publish_tenant_routes(
        stack,
        tenant_slug=services.slug,
        configs=services.channels,
        tracking=services.notifications,
    )


async def _activate_endpoints(stack: Any, services: _Services) -> None:
    await _each_endpoint(stack.convoy.activate_endpoint, services)


async def _activate_workflows(stack: Any, services: _Services) -> None:
    await _each_workflow(stack.n8n.activate_workflow, services)


async def _check_health(stack: Any, services: _Services) -> None:
    for result in await stack.health_probe.check_all(services.context, services.medusa):
        if not result.healthy:
            # The code names the component, so that the operator knows which one to check.
            raise IntegrationError(
                f"{result.component.upper()}_UNHEALTHY", "A component of the tenant is unhealthy"
            )


_Steps = dict[LicenseStep, Callable[[Any, _Services], Awaitable[None]]]
_SUSPEND: _Steps = {
    LicenseStep.KEYGATE_LICENSE: _suspend_license,
    LicenseStep.INGRESS_ROUTES: _withdraw_routes,
    LicenseStep.CONVOY_ENDPOINTS: _pause_endpoints,
    LicenseStep.N8N_WORKFLOWS: _deactivate_workflows,
    LicenseStep.MEDUSA_ACCESS: partial(_set_suspended, suspended=True),
}
_REACTIVATE: _Steps = {
    LicenseStep.MEDUSA_ACCESS: partial(_set_suspended, suspended=False),
    LicenseStep.N8N_WORKFLOWS: _activate_workflows,
    LicenseStep.CONVOY_ENDPOINTS: _activate_endpoints,
    LicenseStep.INGRESS_ROUTES: _publish_routes,
    LicenseStep.KEYGATE_LICENSE: _reinstate_license,
    LicenseStep.HEALTH_CHECK: _check_health,
}


async def _load_services(session: AsyncSession, tenant: Tenant) -> _Services:
    tenant_id = tenant.id
    attempt = await latest_attempt(session, tenant_id)
    token = (
        await get_secret_reference(
            session, attempt_id=attempt.id, secret_name="medusa_internal_token"
        )
        if attempt is not None
        else None
    )
    return _Services(
        slug=tenant.slug,
        license=await tenant_resource(session, tenant_id, ResourceType.KEYGATE_LICENSE),
        medusa=await tenant_resource(session, tenant_id, ResourceType.MEDUSA_INSTANCE),
        medusa_token_ref=token.store_reference if token else None,
        channels=await source_configs(session, tenant_id),
        routes=await route_names(session, tenant_id),
        notifications=await session.get(NotificationTenant, tenant_id) is not None,
        context=tenant_context(tenant, attempt) if attempt is not None else None,
    )


async def run_operation(
    session: AsyncSession, *, engine: AsyncEngine, operation_id: uuid.UUID, stack: Any
) -> LicenseOperationStatus | None:
    """Run the pending steps of an operation. Repeating a finished one does nothing."""
    operation = await session.get(LicenseOperation, operation_id)
    if operation is None:
        return None
    tenant_id = operation.tenant_id
    # Do not keep a transaction open while waiting.
    await session.commit()
    async with tenant_lock(engine, tenant_id):
        operation = await session.get(LicenseOperation, operation_id, populate_existing=True)
        if operation is None or operation.status not in _RUNNABLE:
            return operation.status if operation else None
        started = time.monotonic()
        reactivating = operation.action == LicenseAction.REACTIVATE
        actions = _REACTIVATE if reactivating else _SUSPEND
        tenant = await lock_tenant(session, tenant_id)
        services = await _load_services(session, tenant)
        operation.status = LicenseOperationStatus.RUNNING
        await session.commit()

        for step in operation.steps:
            # The health may have changed since a worker that died checked it.
            if (
                step.status == LicenseStepStatus.SUCCEEDED
                and step.step_key != LicenseStep.HEALTH_CHECK
            ):
                continue
            step.attempts += 1
            try:
                await actions[step.step_key](stack, services)
            except Exception as exc:  # noqa: BLE001
                step.status = LicenseStepStatus.FAILED
                # Only the code: the text of another service can carry secrets.
                step.error_code = (
                    exc.code if isinstance(exc, IntegrationError) else "UNEXPECTED_ERROR"
                )
                logger.error(
                    "license_step_failed",
                    operation_id=str(operation_id),
                    tenant_id=str(tenant_id),
                    step=step.step_key.value,
                    error_code=step.error_code,
                    error_type=type(exc).__name__,
                )
            else:
                step.status = LicenseStepStatus.SUCCEEDED
                step.error_code = None
            step.finished_at = utcnow()
            await session.commit()
            # A suspension still has to apply the other cuts. A reactivation must not go on
            # to receive orders that the tenant cannot process.
            if reactivating and step.status == LicenseStepStatus.FAILED:
                break

        failed = [
            step.step_key.value
            for step in operation.steps
            if step.status == LicenseStepStatus.FAILED
        ]
        if failed:
            operation.status = LicenseOperationStatus.INCOMPLETE
        else:
            tenant = await lock_tenant(session, tenant_id)
            tenant.status = TenantStatus.ACTIVE if reactivating else TenantStatus.SUSPENDED
            if reactivating and await session.get(NotificationTenant, tenant_id) is not None:
                await reactivate_tenant(session, tenant_id=tenant_id)
            operation.status = LicenseOperationStatus.SUCCEEDED
            operation.finished_at = utcnow()
        record_audit(
            session,
            tenant_id=tenant_id,
            operation_id=operation_id,
            action=LicenseAuditAction(operation.action.value),
            outcome=LicenseAuditOutcome.INCOMPLETE if failed else LicenseAuditOutcome.SUCCEEDED,
            actor=operation.last_requested_by,
            reason=operation.reason,
            failed_steps=failed or None,
        )
        await session.commit()
        duration = time.monotonic() - started
        LICENSE_OPERATION_DURATION.labels(
            action=operation.action.value, outcome=operation.status.value
        ).observe(duration)
        logger.info(
            "license_operation_finished",
            operation_id=str(operation_id),
            tenant_id=str(tenant_id),
            action=operation.action.value,
            status=operation.status.value,
            duration_seconds=round(duration, 3),
        )
        return operation.status
