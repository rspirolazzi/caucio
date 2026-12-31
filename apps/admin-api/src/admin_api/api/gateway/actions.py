"""What the Medusa of each merchant asks to its channel. Traefik does not publish it."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Request
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_session
from admin_api.api.gateway.webhooks import get_secret_store
from admin_api.api.internal.notifications import get_gateway_tenant
from admin_api.core.config import Settings, get_settings
from admin_api.domain.channels import Channel
from admin_api.integrations.channels.limits import ChannelLimits
from admin_api.integrations.factory import build_medusa_adapter
from admin_api.schemas.channel_actions import ActionAnswer, ActionRequest, ChannelOrder
from admin_api.services.connections import actions
from admin_api.services.connections.credentials import ChannelClients
from admin_api.services.notifications.gateway import GatewayTenant

router = APIRouter(prefix="/internal/channels/{channel}/orders/{external_order_id}")

# The channels with a client.
RealChannel = Literal[Channel.RAPPI, Channel.PEDIDOSYA]
OrderId = Annotated[str, Path(pattern=r"^[A-Za-z0-9-]{1,64}$")]


async def get_channel_clients(
    request: Request,
    settings: Settings = Depends(get_settings),
    secret_store: Any = Depends(get_secret_store),
) -> ChannelClients:
    """One for the whole process: it keeps the tokens of the channels."""
    state = request.app.state
    if not hasattr(state, "channel_clients"):
        state.channel_clients = ChannelClients(
            settings=settings,
            secret_store=secret_store,
            limits=ChannelLimits.from_url(settings.redis_url),
            medusa=build_medusa_adapter(settings),
        )
    clients: ChannelClients = state.channel_clients
    return clients


@router.post("/actions", response_model=ActionAnswer, response_model_exclude_none=True)
async def send_channel_action(
    channel: RealChannel,
    external_order_id: OrderId,
    body: ActionRequest,
    # Before anything else: without a token there is nothing to say about the body.
    tenant: GatewayTenant = Depends(get_gateway_tenant),
    session: AsyncSession = Depends(get_session),
    clients: ChannelClients = Depends(get_channel_clients),
) -> ActionAnswer:
    return await actions.send_action(session, tenant, clients, channel, external_order_id, body)


@router.get("", response_model=ChannelOrder)
async def get_channel_order(
    channel: RealChannel,
    external_order_id: OrderId,
    tenant: GatewayTenant = Depends(get_gateway_tenant),
    session: AsyncSession = Depends(get_session),
    clients: ChannelClients = Depends(get_channel_clients),
) -> ChannelOrder:
    return await actions.read_order(session, tenant, clients, channel, external_order_id)
