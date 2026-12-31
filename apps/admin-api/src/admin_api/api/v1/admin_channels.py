from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_activity, get_operator, get_session, get_stack
from admin_api.core.errors import ServiceUnavailableError
from admin_api.core.security import OperatorPrincipal
from admin_api.domain.activity import ActivityReference, ActivityTarget
from admin_api.domain.channel_changes import ChannelChange, ChannelChangeStatus
from admin_api.domain.channels import Channel
from admin_api.schemas.channel_changes import (
    ChannelAddRequest,
    ChannelChangeList,
    ChannelChangeView,
    ChannelRemovalImpact,
)
from admin_api.services.activity import ActivityEntry
from admin_api.services.channels.changes import (
    pending_deliveries,
    request_add,
    request_removal,
    retry_change,
)
from admin_api.services.channels.queries import list_changes
from admin_api.services.provisioning.queries import get_tenant_or_404
from admin_api.workers.channel_tasks import enqueue_channel_change

router = APIRouter(prefix="/admin/tenants/{tenant_id}", tags=["Channels"])
Stack = Annotated[Any, Depends(get_stack)]
Session = Annotated[AsyncSession, Depends(get_session)]
Activity = Annotated[ActivityEntry, Depends(get_activity)]
Operator = Annotated[OperatorPrincipal, Depends(get_operator)]


def accept_change(change: ChannelChange, activity: ActivityEntry) -> ChannelChangeView:
    activity.aim_at(ActivityTarget.CHANNEL, change.channel.value)
    activity.refer_to(ActivityReference.CHANNEL_CHANGE, change.id)
    # Also when the request is repeated: the first message may not have reached the queue.
    if change.status == ChannelChangeStatus.QUEUED:
        try:
            enqueue_channel_change(change.id)
        except Exception as exc:  # noqa: BLE001
            raise ServiceUnavailableError(
                "The change was accepted and will start once the queue is available"
            ) from exc
    return ChannelChangeView.model_validate(change)


@router.post(
    "/channels",
    response_model=ChannelChangeView,
    status_code=202,
    summary="Agregar un canal",
)
async def add_channel_endpoint(
    tenant_id: uuid.UUID,
    payload: ChannelAddRequest,
    activity: Activity,
    operator: Operator,
    session: Session,
    stack: Stack,
) -> ChannelChangeView:
    # Before the request, so that a rejected one also says which channel it was.
    activity.aim_at(ActivityTarget.CHANNEL, payload.channel.value)
    change = await request_add(
        session,
        tenant_id=tenant_id,
        channel=payload.channel,
        actor=operator.subject,
        stack=stack,
    )
    return accept_change(change, activity)


@router.delete(
    "/channels/{channel}",
    response_model=ChannelChangeView,
    status_code=202,
    summary="Quitar un canal",
)
async def remove_channel_endpoint(
    tenant_id: uuid.UUID,
    channel: Channel,
    activity: Activity,
    operator: Operator,
    session: Session,
) -> ChannelChangeView:
    change = await request_removal(
        session, tenant_id=tenant_id, channel=channel, actor=operator.subject
    )
    return accept_change(change, activity)


@router.get(
    "/channels/{channel}/removal-impact",
    response_model=ChannelRemovalImpact,
    summary="Consultar qué se perdería al quitar un canal",
)
async def get_channel_removal_impact_endpoint(
    tenant_id: uuid.UUID, channel: Channel, operator: Operator, session: Session, stack: Stack
) -> ChannelRemovalImpact:
    await get_tenant_or_404(session, tenant_id)
    return ChannelRemovalImpact(
        pending_deliveries=await pending_deliveries(
            session, tenant_id=tenant_id, channel=channel, stack=stack
        )
    )


@router.get(
    "/channel-changes",
    response_model=ChannelChangeList,
    summary="Listar los cambios de canales, del más nuevo al más viejo",
)
async def list_channel_changes_endpoint(
    tenant_id: uuid.UUID, operator: Operator, session: Session
) -> ChannelChangeList:
    await get_tenant_or_404(session, tenant_id)
    changes = await list_changes(session, tenant_id)
    return ChannelChangeList(items=[ChannelChangeView.model_validate(item) for item in changes])


@router.post(
    "/channel-changes/{change_id}/retry",
    response_model=ChannelChangeView,
    status_code=202,
    summary="Reintentar un cambio incompleto",
)
async def retry_channel_change_endpoint(
    tenant_id: uuid.UUID,
    change_id: uuid.UUID,
    activity: Activity,
    operator: Operator,
    session: Session,
) -> ChannelChangeView:
    change = await retry_change(
        session, tenant_id=tenant_id, change_id=change_id, actor=operator.subject
    )
    return accept_change(change, activity)
