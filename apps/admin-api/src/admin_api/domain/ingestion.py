from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from admin_api.db.base import Base, enum_type, utcnow
from admin_api.domain.channels import Channel


class SourceConfigStatus(str, Enum):
    PENDING_CREDENTIALS = "pending_credentials"
    CONFIGURED = "configured"
    DISABLED = "disabled"


class ChannelSourceConfig(Base):
    __tablename__ = "channel_source_configs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[Channel] = mapped_column(enum_type(Channel, "tenant_channel"), nullable=False)
    convoy_project_id: Mapped[str] = mapped_column(String(255), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    source_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    public_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    route_name: Mapped[str] = mapped_column(String(255), nullable=False)
    endpoint_id: Mapped[str] = mapped_column(String(255), nullable=False)
    subscription_id: Mapped[str] = mapped_column(String(255), nullable=False)
    n8n_workflow_id: Mapped[str] = mapped_column(String(255), nullable=False)
    hmac_secret_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    endpoint_secret_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Null in the channels created before SPEC-005, until the next reconciliation.
    template_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verifier_profile: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    verifier_profile_version: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key_locations: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    retry_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[SourceConfigStatus] = mapped_column(
        enum_type(SourceConfigStatus, "source_config_status"),
        nullable=False,
        default=SourceConfigStatus.PENDING_CREDENTIALS,
    )
    configured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        Index("uq_channel_source_configs_tenant_channel", "tenant_id", "channel", unique=True),
        Index("uq_channel_source_configs_source", "source_id", unique=True),
        Index("uq_channel_source_configs_endpoint", "endpoint_id", unique=True),
        CheckConstraint(
            "status <> 'configured' OR (hmac_secret_ref IS NOT NULL AND configured_at IS NOT NULL)",
            name="ck_channel_source_configured",
        ),
    )


__all__ = ["ChannelSourceConfig", "SourceConfigStatus"]
