from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from admin_api.db.base import Base, enum_type, utcnow


class ActivityOutcome(str, Enum):
    SUCCEEDED = "succeeded"
    # The work goes on in the background: its state is in the referenced row.
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    FAILED = "failed"


class ActivityTarget(str, Enum):
    CHANNEL = "channel"
    PANEL_USER = "panel_user"
    OPERATOR = "operator"


class ActivityReference(str, Enum):
    LICENSE_OPERATION = "license_operation"
    CHANNEL_CHANGE = "channel_change"
    PROVISIONING_ATTEMPT = "provisioning_attempt"


class OperatorActivity(Base):
    """Written before the action and completed once. A PostgreSQL trigger rejects the rest."""

    __tablename__ = "operator_activity"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    # Null when the account is unknown: the text may be a password typed in the wrong field.
    actor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id"), nullable=True
    )
    target_type: Mapped[ActivityTarget | None] = mapped_column(
        enum_type(ActivityTarget, "operator_activity_target", length=32), nullable=True
    )
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Null until it ends, and forever if the process dies before that.
    outcome: Mapped[ActivityOutcome | None] = mapped_column(
        enum_type(ActivityOutcome, "operator_activity_outcome", length=16), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reference_type: Mapped[ActivityReference | None] = mapped_column(
        enum_type(ActivityReference, "operator_activity_reference", length=32), nullable=True
    )
    reference_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        Index("ix_operator_activity_occurred", "occurred_at", "id"),
        Index("ix_operator_activity_tenant", "tenant_id", "occurred_at"),
        Index("ix_operator_activity_actor", "actor", "occurred_at"),
    )


__all__ = ["ActivityOutcome", "ActivityReference", "ActivityTarget", "OperatorActivity"]
