from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import CHAR, CheckConstraint, DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from admin_api.db.base import Base, enum_type, utcnow
from admin_api.domain.channels import Channel, CredentialStatus


class TenantStatus(str, Enum):
    PROVISIONING = "provisioning"
    ACTIVE = "active"
    PROVISIONING_FAILED = "provisioning_failed"
    SUSPENDED = "suspended"
    # An operation is changing the tenant: it stays here until every step has succeeded.
    SUSPENDING = "suspending"
    REACTIVATING = "reactivating"


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(48), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    country_code: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    plan_code: Mapped[str] = mapped_column(String(64), nullable=False)
    # Last limit read from Keygate. Only used while Keygate does not answer.
    max_sources: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[TenantStatus] = mapped_column(
        enum_type(TenantStatus, "tenant_status"),
        nullable=False,
        default=TenantStatus.PROVISIONING,
    )
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    channels: Mapped[list[TenantChannel]] = relationship(
        back_populates="tenant",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        CheckConstraint("length(slug) BETWEEN 3 AND 48", name="ck_tenants_slug_length"),
        CheckConstraint(
            "country_code IN ('AR','CL','PE','BO')",
            name="ck_tenants_country_code",
        ),
        CheckConstraint("max_sources >= 0", name="ck_tenants_max_sources"),
    )


class TenantChannel(Base):
    __tablename__ = "tenant_channels"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        primary_key=True,
    )
    channel: Mapped[Channel] = mapped_column(
        enum_type(Channel, "tenant_channel"),
        primary_key=True,
    )
    credential_status: Mapped[CredentialStatus] = mapped_column(
        enum_type(CredentialStatus, "credential_status"),
        nullable=False,
        default=CredentialStatus.PENDING_CREDENTIALS,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    tenant: Mapped[Tenant] = relationship(back_populates="channels")
