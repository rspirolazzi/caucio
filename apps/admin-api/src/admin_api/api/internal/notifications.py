from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Response, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_inbox_sessions, get_novu, get_session
from admin_api.core.config import Settings, get_settings
from admin_api.integrations.inbox_sessions import InboxSessions
from admin_api.schemas.notifications import (
    ChannelCredentialsRequest,
    ChannelPublicConfig,
    DeliveryAccepted,
    DeliveryRequest,
    DeliveryResult,
    GatewayError,
    InboxSession,
    InboxSessionRequest,
    OrderPresence,
    TelegramLink,
    TelegramLinkRequest,
    TelegramLinkStatus,
)
from admin_api.services.notifications import credentials, gateway

gateway_token = APIKeyHeader(
    name="X-Notifications-Token", scheme_name="gatewayToken", auto_error=False
)

router = APIRouter(prefix="/internal/notifications", tags=["notifications-gateway"])


async def get_gateway_tenant(
    token: str | None = Security(gateway_token),
    session: AsyncSession = Depends(get_session),
) -> gateway.GatewayTenant:
    return await gateway.authenticate(session, token)


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": GatewayError} for code in codes}


@router.post(
    "/deliveries",
    operation_id="sendDelivery",
    status_code=202,
    response_model=DeliveryAccepted,
    responses=_errors(401, 409, 422, 502, 503),
)
async def send_delivery(
    request: DeliveryRequest,
    tenant: gateway.GatewayTenant = Depends(get_gateway_tenant),
    session: AsyncSession = Depends(get_session),
    novu: Any = Depends(get_novu),
) -> DeliveryAccepted:
    transaction = await gateway.send_delivery(session, tenant, request, novu=novu)
    return DeliveryAccepted(transaction_id=transaction)


@router.get(
    "/deliveries/{delivery_id}/attempts/{attempt}",
    operation_id="getDeliveryResult",
    response_model=DeliveryResult,
    response_model_exclude_none=True,
    responses=_errors(401, 404, 503),
)
async def get_delivery_result(
    delivery_id: uuid.UUID,
    attempt: Annotated[int, Path(ge=1, le=6)],
    tenant: gateway.GatewayTenant = Depends(get_gateway_tenant),
    novu: Any = Depends(get_novu),
) -> DeliveryResult:
    return await gateway.get_delivery_result(tenant, delivery_id, attempt, novu=novu)


@router.get(
    "/orders/{order_id}/presence",
    operation_id="getOrderPresence",
    response_model=OrderPresence,
    responses=_errors(401, 503),
)
async def get_order_presence(
    order_id: Annotated[str, Path(max_length=64)],
    tenant: gateway.GatewayTenant = Depends(get_gateway_tenant),
    novu: Any = Depends(get_novu),
    sessions: InboxSessions = Depends(get_inbox_sessions),
) -> OrderPresence:
    online = await gateway.is_order_online(tenant, order_id, novu=novu, sessions=sessions)
    return OrderPresence(online=online)


@router.post(
    "/inbox-sessions",
    operation_id="createInboxSession",
    status_code=201,
    response_model=InboxSession,
    responses=_errors(401, 409, 422, 503),
)
async def create_inbox_session(
    request: InboxSessionRequest,
    tenant: gateway.GatewayTenant = Depends(get_gateway_tenant),
    novu: Any = Depends(get_novu),
    sessions: InboxSessions = Depends(get_inbox_sessions),
    settings: Settings = Depends(get_settings),
) -> InboxSession:
    return await gateway.create_inbox_session(
        tenant, request.id, novu=novu, sessions=sessions, settings=settings
    )


@router.post(
    "/telegram-links",
    operation_id="createTelegramLink",
    status_code=201,
    response_model=TelegramLink,
    responses=_errors(401, 409, 422, 503),
)
async def create_telegram_link(
    request: TelegramLinkRequest,
    tenant: gateway.GatewayTenant = Depends(get_gateway_tenant),
    novu: Any = Depends(get_novu),
) -> TelegramLink:
    return TelegramLink(
        url=await gateway.create_telegram_link(tenant, request.consumer_id, novu=novu)
    )


@router.get(
    "/telegram-links/{consumer_id}",
    operation_id="getTelegramLink",
    response_model=TelegramLinkStatus,
    responses=_errors(401, 503),
)
async def get_telegram_link(
    consumer_id: uuid.UUID,
    tenant: gateway.GatewayTenant = Depends(get_gateway_tenant),
    novu: Any = Depends(get_novu),
) -> TelegramLinkStatus:
    return TelegramLinkStatus(
        linked=await gateway.is_telegram_linked(tenant, consumer_id, novu=novu)
    )


CredentialChannel = Literal["email", "sms", "telegram"]


@router.put(
    "/channels/{channel}/credentials",
    operation_id="putChannelCredentials",
    response_model=ChannelPublicConfig,
    response_model_exclude_none=True,
    responses=_errors(401, 409, 422, 502, 503),
)
async def put_channel_credentials(
    channel: CredentialChannel,
    request: ChannelCredentialsRequest,
    tenant: gateway.GatewayTenant = Depends(get_gateway_tenant),
    session: AsyncSession = Depends(get_session),
    novu: Any = Depends(get_novu),
) -> ChannelPublicConfig:
    return await credentials.save(
        session,
        tenant,
        channel=channel,
        actor_id=request.actor_id,
        values=request.credentials,
        novu=novu,
    )


@router.delete(
    "/channels/{channel}/credentials",
    operation_id="deleteChannelCredentials",
    status_code=204,
    responses=_errors(401, 409, 502, 503),
)
async def delete_channel_credentials(
    channel: CredentialChannel,
    actor_id: Annotated[str, Query(min_length=1, max_length=255)],
    tenant: gateway.GatewayTenant = Depends(get_gateway_tenant),
    session: AsyncSession = Depends(get_session),
    novu: Any = Depends(get_novu),
) -> Response:
    await credentials.delete(session, tenant, channel=channel, actor_id=actor_id, novu=novu)
    return Response(status_code=204)
