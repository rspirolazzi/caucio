from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import (
    CHAR,
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from admin_api.db.base import Base, enum_type, utcnow
from admin_api.domain.tenant import Tenant, TenantStatus


class AttemptStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class CleanupStatus(str, Enum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    ROLLED_BACK = "rolled_back"
    ROLLBACK_FAILED = "rollback_failed"


class ResourceStatus(str, Enum):
    CREATING = "creating"
    READY = "ready"
    DELETING = "deleting"
    DELETED = "deleted"
    DELETE_FAILED = "delete_failed"


class HealthComponent(str, Enum):
    KEYGATE = "keygate"
    CONVOY = "convoy"
    N8N = "n8n"
    MEDUSA = "medusa"


class HealthStatus(str, Enum):
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"


class PanelUserRole(str, Enum):
    ADMIN = "admin"
    WRITE = "write"
    READ = "read"


class ResourceType:
    KEYGATE_CUSTOMER = "keygate_customer"
    KEYGATE_LICENSE = "keygate_license"
    CONVOY_PROJECT = "convoy_project"
    CONVOY_SOURCE = "convoy_source"
    CONVOY_ENDPOINT = "convoy_endpoint"
    CONVOY_SUBSCRIPTION = "convoy_subscription"
    N8N_CREDENTIAL = "n8n_credential"
    N8N_WORKFLOW = "n8n_workflow"
    TENANT_DB = "tenant_db"
    TENANT_DB_ROLE = "tenant_db_role"
    MEDUSA_INSTANCE = "medusa_instance"
    PANEL_USER = "panel_user"
    PROXY_ROUTE = "proxy_route"
    REDIS_INDEX = "redis_index"
    NOTIFICATIONS = "notifications"


class ProvisioningAttempt(Base):
    __tablename__ = "provisioning_attempts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    request_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[AttemptStatus] = mapped_column(
        enum_type(AttemptStatus, "attempt_status"),
        nullable=False,
        default=AttemptStatus.QUEUED,
    )
    cleanup_status: Mapped[CleanupStatus] = mapped_column(
        enum_type(CleanupStatus, "cleanup_status"),
        nullable=False,
        default=CleanupStatus.NOT_REQUIRED,
    )
    current_step: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failed_step: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    triggered_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cleanup_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cleanup_finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        Index("ix_provisioning_attempts_tenant_created", "tenant_id", "created_at"),
        Index(
            "uq_provisioning_attempts_blocking_tenant",
            "tenant_id",
            unique=True,
            postgresql_where=text(
                "status IN ('queued','running') "
                "OR cleanup_status IN ('pending','running','failed')"
            ),
            sqlite_where=text(
                "status IN ('queued','running') "
                "OR cleanup_status IN ('pending','running','failed')"
            ),
        ),
        CheckConstraint(
            "status <> 'succeeded' OR cleanup_status = 'not_required'",
            name="ck_attempt_succeeded_cleanup",
        ),
        CheckConstraint(
            "status <> 'failed' OR cleanup_status IN ('pending','running','succeeded','failed')",
            name="ck_attempt_failed_cleanup",
        ),
    )


class ProvisioningStep(Base):
    __tablename__ = "provisioning_steps"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("provisioning_attempts.id", ondelete="CASCADE"),
        nullable=False,
    )
    step_key: Mapped[str] = mapped_column(String(64), nullable=False)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[StepStatus] = mapped_column(
        enum_type(StepStatus, "step_status"),
        nullable=False,
        default=StepStatus.PENDING,
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        Index("uq_provisioning_steps_attempt_key", "attempt_id", "step_key", unique=True),
        Index("ix_provisioning_steps_attempt_order", "attempt_id", "step_order"),
    )


class TenantResource(Base):
    __tablename__ = "tenant_resources"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("provisioning_attempts.id", ondelete="CASCADE"),
        nullable=False,
    )
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_key: Mapped[str] = mapped_column(String(128), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[ResourceStatus] = mapped_column(
        enum_type(ResourceStatus, "resource_status"),
        nullable=False,
        default=ResourceStatus.CREATING,
    )
    resource_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        Index(
            "uq_tenant_resources_attempt",
            "attempt_id",
            "resource_type",
            "resource_key",
            unique=True,
        ),
        Index(
            "uq_tenant_resources_active",
            "tenant_id",
            "resource_type",
            "resource_key",
            unique=True,
            postgresql_where=text("status IN ('creating','ready','deleting')"),
            sqlite_where=text("status IN ('creating','ready','deleting')"),
        ),
        Index("ix_tenant_resources_tenant", "tenant_id"),
    )


class SecretReference(Base):
    __tablename__ = "secret_references"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("provisioning_attempts.id", ondelete="CASCADE"),
        nullable=False,
    )
    secret_name: Mapped[str] = mapped_column(String(128), nullable=False)
    store_reference: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        Index("uq_secret_references_attempt_name", "attempt_id", "secret_name", unique=True),
    )


class TenantHealthCheck(Base):
    __tablename__ = "tenant_health_checks"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("provisioning_attempts.id", ondelete="CASCADE"),
        nullable=False,
    )
    component: Mapped[HealthComponent] = mapped_column(
        enum_type(HealthComponent, "health_component"), nullable=False
    )
    status: Mapped[HealthStatus] = mapped_column(
        enum_type(HealthStatus, "health_status"), nullable=False
    )
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_tenant_health_checks_tenant_component", "tenant_id", "component", "checked_at"),
    )


def is_blocking_attempt(attempt: ProvisioningAttempt) -> bool:
    return attempt.status in {AttemptStatus.QUEUED, AttemptStatus.RUNNING} or attempt.cleanup_status in {
        CleanupStatus.PENDING,
        CleanupStatus.RUNNING,
        CleanupStatus.FAILED,
    }


def can_retry_provisioning(tenant: Tenant, latest_attempt: ProvisioningAttempt | None) -> bool:
    if latest_attempt is None:
        return False
    return (
        tenant.status == TenantStatus.PROVISIONING_FAILED
        and latest_attempt.status == AttemptStatus.FAILED
        and latest_attempt.cleanup_status in {CleanupStatus.NOT_REQUIRED, CleanupStatus.SUCCEEDED}
        and not is_blocking_attempt(latest_attempt)
    )


def can_retry_cleanup(attempt: ProvisioningAttempt) -> bool:
    return (
        attempt.status == AttemptStatus.FAILED
        and attempt.cleanup_status == CleanupStatus.FAILED
    )
