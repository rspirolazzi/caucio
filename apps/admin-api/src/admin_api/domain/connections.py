from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import CHAR, CheckConstraint, DateTime, ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from admin_api.db.base import Base, enum_type, utcnow
from admin_api.domain.channels import Channel

# The channels do not say it in the orders. Ecuador uses the dollar.
CURRENCIES = {
    "AR": "ARS",
    "BO": "BOB",
    "BR": "BRL",
    "CL": "CLP",
    "CO": "COP",
    "CR": "CRC",
    "DO": "DOP",
    "EC": "USD",
    "GT": "GTQ",
    "HN": "HNL",
    "MX": "MXN",
    "NI": "NIO",
    "PA": "PAB",
    "PE": "PEN",
    "PY": "PYG",
    "SV": "USD",
    "UY": "UYU",
}

# Where an operator can connect each channel. Without a list, the channel has no real connection.
COUNTRIES: dict[Channel, tuple[str, ...]] = {
    Channel.RAPPI: ("AR", "BR", "CL", "CO", "CR", "EC", "MX", "PE", "UY"),
    Channel.PEDIDOSYA: (
        "AR", "BO", "CL", "CR", "DO", "EC", "GT", "HN", "NI", "PA", "PE", "PY", "SV", "UY",
    ),
}


class ConnectionEnvironment(str, Enum):
    SANDBOX = "sandbox"
    PRODUCTION = "production"


class ConnectionStatus(str, Enum):
    CONNECTING = "connecting"
    CONNECTED = "connected"
    # Orders still arrive. Nothing can be told to the channel until there are other credentials.
    CREDENTIALS_REJECTED = "credentials_rejected"


class ChannelConnection(Base):
    """The real account of a tenant in a channel. Without a row, the channel uses the test format.

    The secrets are in the secret manager: here there are only their references.
    """

    __tablename__ = "channel_connections"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[Channel] = mapped_column(
        enum_type(Channel, "channel_connection_channel", length=32), nullable=False
    )
    environment: Mapped[ConnectionEnvironment] = mapped_column(
        enum_type(ConnectionEnvironment, "channel_connection_environment", length=16),
        nullable=False,
    )
    country: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    store_id: Mapped[str] = mapped_column(String(64), nullable=False)
    chain_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    credentials_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    # Null until the channel gives them: Rappi creates its own when the notices are registered.
    webhook_secrets_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[ConnectionStatus] = mapped_column(
        enum_type(ConnectionStatus, "channel_connection_status", length=24),
        nullable=False,
        default=ConnectionStatus.CONNECTING,
    )
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reconciled_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    configured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        Index("uq_channel_connections_tenant_channel", "tenant_id", "channel", unique=True),
        # Two tenants can never receive the orders of the same store.
        Index(
            "uq_channel_connections_store", "channel", "environment", "store_id", unique=True
        ),
        CheckConstraint("channel IN ('rappi', 'pedidosya')", name="ck_channel_connections_channel"),
        CheckConstraint(
            "(channel = 'pedidosya') = (chain_id IS NOT NULL)", name="ck_channel_connections_chain"
        ),
    )


__all__ = [
    "COUNTRIES",
    "CURRENCIES",
    "ChannelConnection",
    "ConnectionEnvironment",
    "ConnectionStatus",
]
