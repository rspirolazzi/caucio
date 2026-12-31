"""What a merchant answers to its channel, and what the channel says about an order."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import AppError, ErrorCode, NotFoundError
from admin_api.core.logging import get_logger
from admin_api.core.metrics import CHANNEL_ACTIONS, CHANNEL_CONFIRMATION
from admin_api.domain.channels import Channel
from admin_api.integrations.channels.base import (
    ChannelAction,
    ChannelActionNotAllowed,
    ChannelClient,
    ChannelCredentialsRejected,
    ChannelError,
    ChannelOrderNotFound,
    ChannelRateLimited,
)
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.channel_actions import ActionAnswer, ActionRequest, ChannelOrder
from admin_api.services.connections.credentials import ChannelClients, ChannelNotConnected
from admin_api.services.notifications.gateway import GatewayTenant

logger = get_logger(__name__)


def _to_app_error(exc: ChannelError | IntegrationError) -> AppError:
    """A 503 is to try again later. With the others, trying again would be the same."""
    if isinstance(exc, ChannelNotConnected):
        return AppError(status_code=409, code=exc.code, detail="The channel is not connected")
    if isinstance(exc, ChannelActionNotAllowed):
        return AppError(status_code=422, code=exc.code, detail="The channel has no such action")
    if isinstance(exc, ChannelOrderNotFound):
        return NotFoundError(code=exc.code, detail="The channel does not have this order")
    if isinstance(exc, ChannelRateLimited):
        return AppError(
            status_code=503,
            code=exc.code,
            detail="The channel admits no more requests for now",
            headers={"Retry-After": str(exc.retry_after)},
        )
    if isinstance(exc, ChannelCredentialsRejected):
        return AppError(
            status_code=503, code=exc.code, detail="The channel rejected the credentials"
        )
    # Also when the credentials could not be read: the merchant can only wait.
    return AppError(
        status_code=503, code=ErrorCode.CHANNEL_UNAVAILABLE, detail="The channel did not answer"
    )


@asynccontextmanager
async def _client(
    session: AsyncSession, tenant_id: uuid.UUID, channel: Channel, clients: ChannelClients
) -> AsyncIterator[ChannelClient]:
    try:
        async with clients.open(session, tenant_id, channel) as client:
            yield client
    except (ChannelError, IntegrationError) as exc:
        logger.warning(
            "channel_request_failed",
            tenant_id=str(tenant_id),
            channel=channel.value,
            error_code=exc.code,
        )
        raise _to_app_error(exc) from exc


async def send_action(
    session: AsyncSession,
    tenant: GatewayTenant,
    clients: ChannelClients,
    channel: Channel,
    order_id: str,
    request: ActionRequest,
) -> ActionAnswer:
    tenant.ensure_can_send()
    started = time.monotonic()
    counted = {"channel": channel.value, "kind": request.kind}
    try:
        async with _client(session, tenant.tenant_id, channel, clients) as client:
            result = await client.send(
                ChannelAction(
                    kind=request.kind,
                    order_id=order_id,
                    delivery_by=request.delivery_by,
                    attempt=request.attempt,
                    minutes=request.minutes,
                    reason=request.reason,
                    item_ids=tuple(request.item_ids),
                    items=tuple(request.items),
                )
            )
            states = client.profile.status_map
    except AppError as exc:
        CHANNEL_ACTIONS.labels(**counted, outcome=exc.code).inc()
        raise
    outcome = "confirmed" if result.confirmed else "refused"
    CHANNEL_ACTIONS.labels(**counted, outcome=outcome).inc()
    if result.confirmed and request.requested_at:
        elapsed = (datetime.now(UTC) - request.requested_at).total_seconds()
        CHANNEL_CONFIRMATION.labels(**counted).observe(max(elapsed, 0))
    logger.info(
        "channel_action",
        tenant_id=str(tenant.tenant_id),
        channel=channel.value,
        action_id=str(request.action_id),
        kind=request.kind,
        attempt=request.attempt,
        result=outcome,
        notified=result.notified,
        error_code=result.error_code,
        seconds=round(time.monotonic() - started, 3),
    )
    return ActionAnswer(
        result="confirmed" if result.confirmed else "refused",
        notified=result.notified,
        raw_status=result.raw_status,
        status=None if result.confirmed else states.get(result.raw_status or ""),
        error_code=result.error_code,
    )


async def read_order(
    session: AsyncSession,
    tenant: GatewayTenant,
    clients: ChannelClients,
    channel: Channel,
    order_id: str,
) -> ChannelOrder:
    tenant.ensure_can_send()
    async with _client(session, tenant.tenant_id, channel, clients) as client:
        raw_status = await client.get_status(order_id)
        states = client.profile.status_map
    return ChannelOrder(raw_status=raw_status, status=states.get(raw_status))
