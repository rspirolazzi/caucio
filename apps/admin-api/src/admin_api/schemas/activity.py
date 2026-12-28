from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from admin_api.domain.activity import ActivityOutcome, ActivityTarget


class ActivityItem(BaseModel):
    id: uuid.UUID
    occurred_at: datetime
    # `server` for the commands. Null when the account was not recognized.
    actor: str | None
    action: str
    tenant_id: uuid.UUID | None
    # The current one.
    tenant_name: str | None
    target_type: ActivityTarget | None
    target_id: str | None
    # Null if the result was never confirmed.
    outcome: ActivityOutcome | None
    # How the work that the action started is now.
    operation_status: str | None
    error_code: str | None
    correlation_id: str


class ActivityPage(BaseModel):
    items: list[ActivityItem]
    next_cursor: str | None
