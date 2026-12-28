from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from admin_api.domain.channel_changes import ChannelChangeAction, ChannelChangeStatus
from admin_api.domain.channels import Channel


class ChannelAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Channel


class ChannelChangeView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    channel: Channel
    action: ChannelChangeAction
    status: ChannelChangeStatus
    failed_step: str | None
    error_code: str | None
    requested_by: str
    last_requested_by: str
    created_at: datetime
    finished_at: datetime | None


class ChannelChangeList(BaseModel):
    items: list[ChannelChangeView]


class ChannelRemovalImpact(BaseModel):
    pending_deliveries: int | None = Field(ge=0, description="Null if Convoy does not answer.")
