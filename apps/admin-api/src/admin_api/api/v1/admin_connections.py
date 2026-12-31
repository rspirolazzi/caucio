from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_activity, get_operator, get_session, get_stack
from admin_api.api.v1.admin_channels import accept_change
from admin_api.core.config import Settings, get_settings
from admin_api.core.errors import (
    AppError,
    ConflictError,
    ErrorCode,
    NotFoundError,
    ValidationAppError,
)
from admin_api.core.logging import get_logger
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.channels import Channel
from admin_api.domain.connections import COUNTRIES
from admin_api.integrations.channels.base import (
    ChannelCredentialsRejected,
    ChannelError,
    ChannelStoreNotFound,
    Credentials,
)
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.channel_changes import ChannelChangeView
from admin_api.schemas.connections import ConnectionRequest, ConnectionView
from admin_api.services.activity import ActivityEntry
from admin_api.services.channels.changes import request_connect, request_disconnect
from admin_api.services.channels.queries import unfinished_changes
from admin_api.services.connections.connect import ConnectionData, channel_clients, recheck
from admin_api.services.connections.credentials import (
    ChannelClients,
    ChannelNotConnected,
    get_connection,
)
from admin_api.services.ingestion.source_config import get_source_config, get_tenant_channel
from admin_api.services.provisioning.queries import get_tenant_or_404
from admin_api.services.tenants.status import ensure_active

logger = get_logger(__name__)
router = APIRouter(
    prefix="/admin/tenants/{tenant_id}/channels/{channel}/connection", tags=["Channels"]
)
Stack = Annotated[Any, Depends(get_stack)]
Session = Annotated[AsyncSession, Depends(get_session)]
Activity = Annotated[ActivityEntry, Depends(get_activity)]
Operator = Annotated[OperatorPrincipal, Depends(get_operator)]
Configuration = Annotated[Settings, Depends(get_settings)]
# The channels with a client.
RealChannel = Literal[Channel.RAPPI, Channel.PEDIDOSYA]


def _channel_error(exc: ChannelError | IntegrationError) -> AppError:
    if isinstance(exc, ChannelNotConnected):
        return ConflictError(code=exc.code, detail="The channel is not connected")
    if isinstance(exc, ChannelCredentialsRejected):
        return AppError(
            status_code=422, code=exc.code, detail="The channel does not accept the credentials"
        )
    if isinstance(exc, ChannelStoreNotFound):
        return AppError(
            status_code=422, code=exc.code, detail="The credentials do not reach this store"
        )
    return AppError(
        status_code=503, code=ErrorCode.CHANNEL_UNAVAILABLE, detail="The channel did not answer"
    )


@asynccontextmanager
async def _clients(settings: Settings, stack: Any) -> AsyncIterator[ChannelClients]:
    async with channel_clients(settings, stack.secret_store, stack.medusa) as clients:
        try:
            yield clients
        except ChannelError as exc:
            raise _channel_error(exc) from exc


def _check_fields(channel: Channel, payload: ConnectionRequest) -> None:
    """What depends on the channel, that is in the address and not in the body."""
    problems = []
    if payload.country not in COUNTRIES[channel]:
        problems.append(("country", "The channel cannot be connected in this country"))
    for name in ("chain_id", "webhook_secret"):
        if (getattr(payload, name) is not None) != (channel == Channel.PEDIDOSYA):
            problems.append((name, "Only PedidosYa has this value, and it needs it"))
    if problems:
        raise ValidationAppError(
            errors=[{"field": f"body.{name}", "message": text} for name, text in problems]
        )


async def _view(session: AsyncSession, tenant_id: uuid.UUID, channel: Channel) -> ConnectionView:
    config = await get_source_config(session, tenant_id, channel)
    if config is None or await get_tenant_channel(session, tenant_id, channel) is None:
        raise NotFoundError(
            code=ErrorCode.CHANNEL_NOT_SELECTED, detail="The tenant does not have this channel"
        )
    connection = await get_connection(session, tenant_id, channel)
    if connection is not None:
        await session.refresh(connection)
    change = (await unfinished_changes(session, tenant_id)).get(channel)
    return ConnectionView(
        channel=channel,
        webhook_url=config.public_url,
        countries=list(COUNTRIES[channel]),
        status=connection.status if connection else None,
        environment=connection.environment if connection else None,
        country=connection.country if connection else None,
        store_id=connection.store_id if connection else None,
        chain_id=connection.chain_id if connection else None,
        error_code=connection.error_code if connection else None,
        checked_at=connection.checked_at if connection else None,
        configured_at=connection.configured_at if connection else None,
        change=ChannelChangeView.model_validate(change) if change else None,
    )


@router.get(
    "", response_model=ConnectionView, summary="Consultar la conexión real de un canal, sin claves"
)
async def get_channel_connection_endpoint(
    tenant_id: uuid.UUID, channel: RealChannel, operator: Operator, session: Session
) -> ConnectionView:
    await get_tenant_or_404(session, tenant_id)
    return await _view(session, tenant_id, channel)


@router.put(
    "",
    response_model=ChannelChangeView,
    status_code=202,
    summary="Conectar un canal, o reemplazar su conexión",
)
async def connect_channel_endpoint(
    tenant_id: uuid.UUID,
    channel: RealChannel,
    payload: ConnectionRequest,
    activity: Activity,
    operator: Operator,
    session: Session,
    stack: Stack,
    settings: Configuration,
) -> ChannelChangeView:
    _check_fields(channel, payload)
    async with _clients(settings, stack) as clients:
        change = await request_connect(
            session,
            tenant_id=tenant_id,
            channel=channel,
            data=ConnectionData(
                environment=payload.environment,
                country=payload.country,
                store_id=payload.store_id,
                chain_id=payload.chain_id,
                credentials=Credentials(payload.client_id, payload.client_secret),
                webhook_secret=payload.webhook_secret,
            ),
            expected_configured_at=payload.expected_configured_at,
            actor=operator.subject,
            stack=stack,
            clients=clients,
        )
    return accept_change(change, activity)


@router.post(
    "/check", response_model=ConnectionView, summary="Volver a comprobar la conexión de un canal"
)
async def check_channel_connection_endpoint(
    tenant_id: uuid.UUID,
    channel: RealChannel,
    operator: Operator,
    session: Session,
    stack: Stack,
    settings: Configuration,
) -> ConnectionView:
    ensure_active(await get_tenant_or_404(session, tenant_id))
    async with _clients(settings, stack) as clients:
        try:
            await recheck(session, tenant_id=tenant_id, channel=channel, clients=clients)
        except IntegrationError as exc:
            logger.error("channel_credentials_not_read", error_code=exc.code)
            raise _channel_error(exc) from exc
    return await _view(session, tenant_id, channel)


@router.delete(
    "",
    response_model=ChannelChangeView,
    status_code=202,
    summary="Desconectar un canal y volver al formato de prueba",
)
async def disconnect_channel_endpoint(
    tenant_id: uuid.UUID,
    channel: RealChannel,
    activity: Activity,
    operator: Operator,
    session: Session,
    stack: Stack,
    confirm_open_orders: Annotated[
        bool, Query(description="Also with orders that nobody finished.")
    ] = False,
) -> ChannelChangeView:
    change = await request_disconnect(
        session,
        tenant_id=tenant_id,
        channel=channel,
        confirm_open_orders=confirm_open_orders,
        actor=operator.subject,
        stack=stack,
    )
    return accept_change(change, activity)
