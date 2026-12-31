from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from admin_api.db.base import Base, enum_type, utcnow
from admin_api.domain.channels import Channel


class ChannelChangeAction(str, Enum):
    ADD = "add"
    REMOVE = "remove"
    CONNECT = "connect"
    DISCONNECT = "disconnect"


class ChannelChangeStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    INCOMPLETE = "incomplete"
    SUCCEEDED = "succeeded"
    # The channel was removed before it was completely added.
    CANCELLED = "cancelled"


_UNFINISHED = "status NOT IN ('succeeded', 'cancelled')"


class ChannelChange(Base):
    """One channel added to, or removed from, a tenant that already works."""

    __tablename__ = "channel_changes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    channel: Mapped[Channel] = mapped_column(
        enum_type(Channel, "channel_change_channel", length=32), nullable=False
    )
    action: Mapped[ChannelChangeAction] = mapped_column(
        enum_type(ChannelChangeAction, "channel_change_action", length=16), nullable=False
    )
    status: Mapped[ChannelChangeStatus] = mapped_column(
        enum_type(ChannelChangeStatus, "channel_change_status", length=16),
        nullable=False,
        default=ChannelChangeStatus.QUEUED,
    )
    failed_step: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    last_requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_channel_changes_tenant_created", "tenant_id", "created_at"),
        Index(
            "uq_channel_changes_unfinished",
            "tenant_id",
            "channel",
            unique=True,
            postgresql_where=text(_UNFINISHED),
            sqlite_where=text(_UNFINISHED),
        ),
    )


__all__ = ["ChannelChange", "ChannelChangeAction", "ChannelChangeStatus"]
