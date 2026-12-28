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
    Integer,
    String,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from admin_api.db.base import Base, enum_type, utcnow


class LicenseAction(str, Enum):
    SUSPEND = "suspend"
    REACTIVATE = "reactivate"


class LicenseOperationStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    INCOMPLETE = "incomplete"
    SUCCEEDED = "succeeded"


class LicenseStepStatus(str, Enum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class LicenseStep(str, Enum):
    """In suspension order. A reactivation runs them backwards and ends with the health check."""

    KEYGATE_LICENSE = "keygate_license"
    INGRESS_ROUTES = "ingress_routes"
    CONVOY_ENDPOINTS = "convoy_endpoints"
    N8N_WORKFLOWS = "n8n_workflows"
    MEDUSA_ACCESS = "medusa_access"
    HEALTH_CHECK = "health_check"


class LicenseAuditAction(str, Enum):
    ISSUE = "issue"
    SUSPEND = "suspend"
    REACTIVATE = "reactivate"
    CHANGE_PLAN = "change_plan"
    REVOKE = "revoke"


class LicenseAuditOutcome(str, Enum):
    REQUESTED = "requested"
    SUCCEEDED = "succeeded"
    INCOMPLETE = "incomplete"
    REJECTED = "rejected"
    FAILED = "failed"


class LicenseOperation(Base):
    __tablename__ = "license_operations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    action: Mapped[LicenseAction] = mapped_column(
        enum_type(LicenseAction, "license_operation_action"), nullable=False
    )
    status: Mapped[LicenseOperationStatus] = mapped_column(
        enum_type(LicenseOperationStatus, "license_operation_status"),
        nullable=False,
        default=LicenseOperationStatus.QUEUED,
    )
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    last_requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    steps: Mapped[list[LicenseOperationStep]] = relationship(
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="LicenseOperationStep.step_order",
    )

    __table_args__ = (
        Index("ix_license_operations_tenant_created", "tenant_id", "created_at"),
        # One unfinished operation per tenant, also for simultaneous requests.
        Index(
            "uq_license_operations_unfinished",
            "tenant_id",
            unique=True,
            postgresql_where=text("status <> 'succeeded'"),
            sqlite_where=text("status <> 'succeeded'"),
        ),
        CheckConstraint(
            "action <> 'suspend' OR reason IS NOT NULL", name="ck_license_operations_reason"
        ),
    )


class LicenseOperationStep(Base):
    __tablename__ = "license_operation_steps"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    operation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("license_operations.id", ondelete="CASCADE"),
        nullable=False,
    )
    step_key: Mapped[LicenseStep] = mapped_column(
        enum_type(LicenseStep, "license_step_key", length=32), nullable=False
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[LicenseStepStatus] = mapped_column(
        enum_type(LicenseStepStatus, "license_step_status"),
        nullable=False,
        default=LicenseStepStatus.PENDING,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("uq_license_operation_steps_key", "operation_id", "step_key", unique=True),
    )


class LicenseAuditLog(Base):
    """Append-only: a PostgreSQL trigger rejects updates and deletes."""

    __tablename__ = "license_audit_log"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id"), nullable=False
    )
    operation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("license_operations.id"), nullable=True
    )
    action: Mapped[LicenseAuditAction] = mapped_column(
        enum_type(LicenseAuditAction, "license_audit_action"), nullable=False
    )
    outcome: Mapped[LicenseAuditOutcome] = mapped_column(
        enum_type(LicenseAuditOutcome, "license_audit_outcome"), nullable=False
    )
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (Index("ix_license_audit_log_tenant", "tenant_id", "occurred_at"),)


__all__ = [
    "LicenseAction",
    "LicenseAuditAction",
    "LicenseAuditLog",
    "LicenseAuditOutcome",
    "LicenseOperation",
    "LicenseOperationStatus",
    "LicenseOperationStep",
    "LicenseStep",
    "LicenseStepStatus",
]
