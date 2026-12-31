"""Contract: specs/008-channel-integrations/contracts/channel-gateway.openapi.yaml"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from admin_api.integrations.channels.base import ActionKind, DeliveryBy

Short = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class ActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    # Only to follow it in the logs: the channels have no idempotency keys.
    action_id: uuid.UUID
    attempt: int = Field(ge=1)
    # Only to measure how long the confirmation took.
    requested_at: AwareDatetime | None = None
    kind: ActionKind
    delivery_by: DeliveryBy
    minutes: int | None = Field(default=None, ge=1, le=240)
    reason: Short | None = None
    item_ids: list[Short] = Field(default_factory=list, max_length=100)
    items: list[dict[str, Any]] = Field(default_factory=list, max_length=200)


class ActionAnswer(BaseModel):
    result: Literal["confirmed", "refused"]
    notified: bool
    raw_status: str | None = None
    status: str | None = None
    error_code: str | None = None


class ChannelOrder(BaseModel):
    raw_status: str
    # Null when it is not one of the states of an order.
    status: str | None
