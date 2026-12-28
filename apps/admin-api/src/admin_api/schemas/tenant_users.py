from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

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


class PanelUserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=255)
    role: PanelUserRole


class PanelUserRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: PanelUserRole
    # The one that the operator was seeing.
    expected_role: PanelUserRole


class PanelUserWithPassword(BaseModel):
    """The password is not stored, so it cannot be shown again."""

    user: PanelUser
    temporary_password: str
    expires_at: datetime
