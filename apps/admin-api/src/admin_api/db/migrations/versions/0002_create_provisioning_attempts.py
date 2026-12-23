"""create provisioning attempts and steps

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "provisioning_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("request_snapshot", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "running",
                "succeeded",
                "failed",
                name="attempt_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "cleanup_status",
            sa.Enum(
                "not_required",
                "pending",
                "running",
                "succeeded",
                "failed",
                name="cleanup_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("current_step", sa.String(length=64), nullable=True),
        sa.Column("failed_step", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("triggered_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cleanup_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cleanup_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
        sa.CheckConstraint(
            "status <> 'succeeded' OR cleanup_status = 'not_required'",
            name="ck_attempt_succeeded_cleanup",
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR cleanup_status IN ('pending','running','succeeded','failed')",
            name="ck_attempt_failed_cleanup",
        ),
    )
    op.create_index(
        "ix_provisioning_attempts_tenant_created",
        "provisioning_attempts",
        ["tenant_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_provisioning_attempts_blocking_tenant",
        "provisioning_attempts",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('queued','running') OR cleanup_status IN ('pending','running','failed')"
        ),
        sqlite_where=sa.text(
            "status IN ('queued','running') OR cleanup_status IN ('pending','running','failed')"
        ),
    )
    op.create_table(
        "provisioning_steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("step_key", sa.String(length=64), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "running",
                "succeeded",
                "failed",
                "skipped",
                "rolled_back",
                "rollback_failed",
                name="step_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["provisioning_attempts.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_provisioning_steps_attempt_key",
        "provisioning_steps",
        ["attempt_id", "step_key"],
        unique=True,
    )
    op.create_index(
        "ix_provisioning_steps_attempt_order",
        "provisioning_steps",
        ["attempt_id", "step_order"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("provisioning_steps")
    op.drop_table("provisioning_attempts")
