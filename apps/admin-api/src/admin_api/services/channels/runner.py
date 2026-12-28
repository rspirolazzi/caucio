"""Execution of the changes. Every step accepts that its work is already done."""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from enum import Enum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from admin_api.core.config import Settings
from admin_api.core.logging import get_logger
from admin_api.core.metrics import CHANNEL_CHANGE_DURATION
from admin_api.db.base import utcnow
from admin_api.domain.channel_changes import (
    ChannelChange,
    ChannelChangeAction,
    ChannelChangeStatus,
)
from admin_api.domain.channels import Channel
from admin_api.domain.provisioning import ResourceType, SecretReference
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import ExternalRef, IntegrationError
from admin_api.services.ingestion.reconciliation import ensure_channel, shared_resources
from admin_api.services.ingestion.source_config import get_source_config, route_name_for
from admin_api.services.licensing.locks import tenant_lock
from admin_api.services.licensing.operations import lock_tenant
from admin_api.services.licensing.resources import tenant_resource
from admin_api.services.provisioning.intake import latest_attempt
from admin_api.services.provisioning.state import endpoint_secret_name, ensure_secret

logger = get_logger(__name__)

_RUNNABLE = {ChannelChangeStatus.QUEUED, ChannelChangeStatus.RUNNING}


class ChannelStep(str, Enum):
    INGRESS_ROUTE = "ingress_route"
    N8N_WORKFLOW = "n8n_workflow"
    CONVOY_OBJECTS = "convoy_objects"
    SOURCE_CONFIG = "source_config"


async def _add(
    session: AsyncSession,
    *,
    tenant: Tenant,
    channel: Channel,
    stack: Any,
    settings: Settings,
    begin: Callable[[ChannelStep], None],
) -> None:
    begin(ChannelStep.N8N_WORKFLOW)
    attempt = await latest_attempt(session, tenant.id)
    if attempt is None:
        raise IntegrationError("ATTEMPT_NOT_FOUND", "The tenant was never provisioned")
    # Before the other services use it, so that a failure does not leave it without a record.
    await ensure_secret(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        secret_store=stack.secret_store,
        secret_name=endpoint_secret_name(channel),
    )
    await session.commit()
    resources = await shared_resources(
        session, tenant=tenant, attempt=attempt, stack=stack, settings=settings
    )
    if resources is None:
        raise IntegrationError("CONVOY_PROJECT_NOT_FOUND", "The tenant has no Convoy project")
    project, credential_id = resources
    if credential_id is None:
        # The workflow could not deliver any order.
        raise IntegrationError("N8N_CREDENTIAL_NOT_FOUND", "The tenant has no n8n credential")
    await ensure_channel(
        session,
        tenant=tenant,
        attempt=attempt,
        stack=stack,
        settings=settings,
        channel=channel,
        project=project,
        credential_id=credential_id,
        on_convoy=lambda: begin(ChannelStep.CONVOY_OBJECTS),
        on_save=lambda: begin(ChannelStep.SOURCE_CONFIG),
    )


async def _remove(
    session: AsyncSession,
    *,
    tenant: Tenant,
    channel: Channel,
    stack: Any,
    settings: Settings,
    begin: Callable[[ChannelStep], None],
) -> None:
    config = await get_source_config(session, tenant.id, channel)
    project = await tenant_resource(session, tenant.id, ResourceType.CONVOY_PROJECT)
    if project is None and config is not None:
        project = ExternalRef(config.convoy_project_id)

    begin(ChannelStep.INGRESS_ROUTE)
    await stack.traefik.delete_route(route_name_for(tenant.slug, channel))
    begin(ChannelStep.CONVOY_OBJECTS)
    if project is not None:
        await stack.convoy.delete_channel(project, tenant.slug, channel)
    begin(ChannelStep.N8N_WORKFLOW)
    await stack.n8n.delete_channel(tenant.slug, channel)

    begin(ChannelStep.SOURCE_CONFIG)
    references = await session.scalars(
        select(SecretReference).where(
            SecretReference.tenant_id == tenant.id,
            SecretReference.secret_name == endpoint_secret_name(channel),
        )
    )
    for reference in references.all():
        await stack.secret_store.delete(reference.store_reference)
        await session.delete(reference)
    if config is not None:
        if config.hmac_secret_ref:
            await stack.secret_store.delete(config.hmac_secret_ref)
        await session.delete(config)


_ACTIONS: dict[ChannelChangeAction, Callable[..., Awaitable[None]]] = {
    ChannelChangeAction.ADD: _add,
    ChannelChangeAction.REMOVE: _remove,
}


async def run_change(
    session: AsyncSession,
    *,
    engine: AsyncEngine,
    change_id: uuid.UUID,
    stack: Any,
    settings: Settings,
) -> ChannelChangeStatus | None:
    """Run every step of a change. Repeating a finished one does nothing."""
    change = await session.get(ChannelChange, change_id)
    if change is None:
        return None
    tenant_id = change.tenant_id
    # Do not keep a transaction open while waiting.
    await session.commit()
    async with tenant_lock(engine, tenant_id):
        change = await session.get_one(ChannelChange, change_id, populate_existing=True)
        if change.status not in _RUNNABLE:
            return change.status
        started = time.monotonic()
        # With the row locked, an operation of the license is accepted before or after this.
        tenant = await lock_tenant(session, tenant_id)
        active = tenant.status == TenantStatus.ACTIVE
        channel, action = change.channel, change.action
        change.status = ChannelChangeStatus.RUNNING
        await session.commit()

        step: ChannelStep | None = None
        error_code: str | None = None

        def begin(value: ChannelStep) -> None:
            nonlocal step
            step = value

        try:
            if not active:
                # A suspension goes first, and it already changed these services.
                raise IntegrationError("TENANT_NOT_ACTIVE", "The tenant is not active")
            await _ACTIONS[action](
                session,
                tenant=tenant,
                channel=channel,
                stack=stack,
                settings=settings,
                begin=begin,
            )
            await session.flush()
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            # Only the code: the text of another service can carry secrets.
            error_code = exc.code if isinstance(exc, IntegrationError) else "UNEXPECTED_ERROR"
            logger.error(
                "channel_change_step_failed",
                change_id=str(change_id),
                tenant_id=str(tenant_id),
                channel=channel.value,
                step=step.value if step else None,
                error_code=error_code,
                error_type=type(exc).__name__,
            )

        # In the same transaction as the configuration, so both are seen at once.
        change = await session.get_one(ChannelChange, change_id, populate_existing=True)
        change.error_code = error_code
        change.failed_step = step.value if step and error_code else None
        if error_code:
            change.status = ChannelChangeStatus.INCOMPLETE
        else:
            change.status = ChannelChangeStatus.SUCCEEDED
            change.finished_at = utcnow()
        await session.commit()
        duration = time.monotonic() - started
        CHANNEL_CHANGE_DURATION.labels(
            action=action.value, outcome=change.status.value
        ).observe(duration)
        logger.info(
            "channel_change_finished",
            change_id=str(change_id),
            tenant_id=str(tenant_id),
            channel=channel.value,
            action=action.value,
            status=change.status.value,
            duration_seconds=round(duration, 3),
        )
        return change.status
