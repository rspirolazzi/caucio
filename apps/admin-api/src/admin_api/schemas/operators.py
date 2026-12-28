from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from admin_api.domain.operators import Operator, OperatorRole, OperatorSession, SessionStage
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
