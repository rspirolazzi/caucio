"""create tenant resources, secrets and health checks

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tenant_resources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_key", sa.String(length=128), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "creating",
                "ready",
                "deleting",
                "deleted",
                "delete_failed",
                name="resource_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["provisioning_attempts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_tenant_resources_attempt",
        "tenant_resources",
        ["attempt_id", "resource_type", "resource_key"],
        unique=True,
    )
    op.create_index(
        "uq_tenant_resources_active",
        "tenant_resources",
        ["tenant_id", "resource_type", "resource_key"],
        unique=True,
        postgresql_where=sa.text("status IN ('creating','ready','deleting')"),
        sqlite_where=sa.text("status IN ('creating','ready','deleting')"),
    )
    op.create_index(
        "ix_tenant_resources_tenant",
        "tenant_resources",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "secret_references",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("secret_name", sa.String(length=128), nullable=False),
        sa.Column("store_reference", sa.String(length=255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["provisioning_attempts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_secret_references_attempt_name",
        "secret_references",
        ["attempt_id", "secret_name"],
        unique=True,
    )
    op.create_table(
        "tenant_health_checks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column(
            "component",
            sa.Enum(
                "keygate",
                "convoy",
                "n8n",
                "medusa",
                name="health_component",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "healthy",
                "unhealthy",
                name="health_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(["attempt_id"], ["provisioning_attempts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tenant_health_checks_tenant_component",
        "tenant_health_checks",
        ["tenant_id", "component", "checked_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("tenant_health_checks")
    op.drop_table("secret_references")
    op.drop_table("tenant_resources")
