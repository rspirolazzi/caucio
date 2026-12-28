from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import CHAR, DateTime, ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from admin_api.db.base import Base, enum_type, utcnow


class NotificationChannel(str, Enum):
    IN_APP = "in_app"
    EMAIL = "email"
    SMS = "sms"
    TELEGRAM = "telegram"


class CredentialAction(str, Enum):
    CREATED = "created"
    REPLACED = "replaced"
    DELETED = "deleted"
    TESTED = "tested"


class NotificationTenant(Base):
    """Tenant allowed to use the gateway. Only the hash of its token is stored."""

    __tablename__ = "notification_tenants"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    token_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (Index("uq_notification_tenants_token_hash", "token_hash", unique=True),)


class NotificationCredentialAudit(Base):
    """Append-only record of credential operations. It never contains values."""

    __tablename__ = "notification_credential_audit"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[NotificationChannel] = mapped_column(
        enum_type(NotificationChannel, "notification_channel"), nullable=False
    )
    action: Mapped[CredentialAction] = mapped_column(
        enum_type(CredentialAction, "notification_credential_action"), nullable=False
    )
    actor_id: Mapped[str] = mapped_column(String(255), nullable=False)
    result: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        Index("ix_notification_credential_audit_tenant", "tenant_id", "occurred_at"),
    )


__all__ = [
    "CredentialAction",
    "NotificationChannel",
    "NotificationCredentialAudit",
    "NotificationTenant",
]
