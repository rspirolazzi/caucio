from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from admin_api.domain.provisioning import PanelUserRole

MAX_PANEL_USERS = 3


class PanelUser(BaseModel):
    """`pending` until the user changes the temporary password."""

    id: uuid.UUID
    email: str
    role: PanelUserRole
    status: Literal["pending", "active", "revoked"]
    password_expires_at: datetime | None
    created_at: datetime
    revoked_at: datetime | None


class PanelUserList(BaseModel):
    # Revoked users do not count for the limit.
    limit: int
    items: list[PanelUser]
