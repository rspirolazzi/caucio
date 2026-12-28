from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from admin_api.db.base import utcnow
from admin_api.domain.operators import (
    Operator,
    OperatorRole,
    OperatorSession,
    OperatorStatus,
    SessionStage,
)
from admin_api.services.operators.accounts import pending_steps
from admin_api.services.operators.sessions import as_utc


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=255)
    password: str = Field(max_length=128)
    code: str | None = Field(default=None, max_length=32)


class PasswordSetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(min_length=12, max_length=128)


class MfaConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(pattern=r"^[0-9]{6}$")


class SessionOperator(BaseModel):
    id: uuid.UUID
    email: str
    role: OperatorRole


class SessionResponse(BaseModel):
    stage: SessionStage
    # The steps that are missing in `setup`.
    pending: list[Literal["password", "mfa"]]
    operator: SessionOperator
    expires_at: datetime

    @classmethod
    def of(cls, row: OperatorSession, operator: Operator) -> SessionResponse:
        return cls.model_validate(
            {
                "stage": row.stage,
                "pending": pending_steps(operator),
                "operator": {
                    "id": operator.id, "email": operator.email, "role": operator.role
                },
                "expires_at": as_utc(row.expires_at),
            }
        )


class MfaSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str


class MfaConfirmResponse(BaseModel):
    session: SessionResponse
    recovery_codes: list[str]


class OperatorView(BaseModel):
    id: uuid.UUID
    email: str
    role: OperatorRole
    status: OperatorStatus
    # The temporary password or the second factor is still missing.
    setup_pending: bool
    # By too many failed attempts, for some minutes.
    locked: bool
    last_login_at: datetime | None
    created_at: datetime

    @classmethod
    def of(cls, operator: Operator) -> OperatorView:
        locked_until, last_login = operator.locked_until, operator.last_login_at
        return cls(
            id=operator.id,
            email=operator.email,
            role=operator.role,
            status=operator.status,
            setup_pending=bool(pending_steps(operator)),
            locked=locked_until is not None and as_utc(locked_until) > utcnow(),
            last_login_at=last_login and as_utc(last_login),
            created_at=as_utc(operator.created_at),
        )


class OperatorList(BaseModel):
    items: list[OperatorView]


class OperatorCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=255)
    role: OperatorRole


class OperatorUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: OperatorRole
    status: OperatorStatus
    # What the person who asks for the change was seeing.
    expected_role: OperatorRole
    expected_status: OperatorStatus


class OperatorWithPassword(BaseModel):
    """The password is not stored, so it cannot be shown again."""

    operator: OperatorView
    temporary_password: str
    expires_at: datetime

    @classmethod
    def of(cls, operator: Operator, password: str) -> OperatorWithPassword:
        assert operator.password_expires_at is not None
        return cls(
            operator=OperatorView.of(operator),
            temporary_password=password,
            expires_at=as_utc(operator.password_expires_at),
        )
