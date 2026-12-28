from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from admin_api.db.base import Base, enum_type, utcnow


class OperatorRole(str, Enum):
    ADMIN = "admin"
    READ = "read"


class OperatorStatus(str, Enum):
    ACTIVE = "active"
    DISABLED = "disabled"


class SessionStage(str, Enum):
    """`setup` can only change the temporary password and enroll the second factor."""

    SETUP = "setup"
    ACTIVE = "active"


class Operator(Base):
    """A person who runs the platform. Accounts are disabled, never deleted."""

    __tablename__ = "operators"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # In lower case, so that it is unique for a person.
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    role: Mapped[OperatorRole] = mapped_column(
        enum_type(OperatorRole, "operator_role", length=16), nullable=False
    )
    status: Mapped[OperatorStatus] = mapped_column(
        enum_type(OperatorStatus, "operator_status", length=16),
        nullable=False,
        default=OperatorStatus.ACTIVE,
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    password_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    mfa_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    mfa_last_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class OperatorSession(Base):
    __tablename__ = "operator_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    operator_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("operators.id"), nullable=False
    )
    # SHA-256 of the cookie: a copy of the table does not open a session.
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    stage: Mapped[SessionStage] = mapped_column(
        enum_type(SessionStage, "operator_session_stage", length=16), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_operator_sessions_operator", "operator_id"),)


class OperatorRecoveryCode(Base):
    __tablename__ = "operator_recovery_codes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    operator_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("operators.id", ondelete="CASCADE"), nullable=False
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("uq_operator_recovery_codes_hash", "operator_id", "code_hash", unique=True),
    )


__all__ = [
    "Operator",
    "OperatorRecoveryCode",
    "OperatorRole",
    "OperatorSession",
    "OperatorStatus",
    "SessionStage",
]
