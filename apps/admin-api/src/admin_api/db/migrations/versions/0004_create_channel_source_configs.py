"""create channel_source_configs

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "channel_source_configs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "channel",
            sa.Enum(
                "pedidosya",
                "rappi",
                "mercado_libre",
                "glovo",
                "uber_eats",
                "cabify",
                name="tenant_channel",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("convoy_project_id", sa.String(length=255), nullable=False),
        sa.Column("source_id", sa.String(length=255), nullable=False),
        sa.Column("source_url", sa.String(length=1024), nullable=False),
        sa.Column("public_url", sa.String(length=1024), nullable=False),
        sa.Column("route_name", sa.String(length=255), nullable=False),
        sa.Column("endpoint_id", sa.String(length=255), nullable=False),
        sa.Column("subscription_id", sa.String(length=255), nullable=False),
        sa.Column("n8n_workflow_id", sa.String(length=255), nullable=False),
        sa.Column("hmac_secret_ref", sa.String(length=255), nullable=True),
        sa.Column("endpoint_secret_ref", sa.String(length=255), nullable=True),
        sa.Column("verifier_profile", sa.JSON(), nullable=False),
        sa.Column("verifier_profile_version", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key_locations", sa.JSON(), nullable=False),
        sa.Column("retry_policy", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending_credentials",
                "configured",
                "disabled",
                name="source_config_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("configured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "channel", name="uq_channel_source_configs_tenant_channel"),
        sa.UniqueConstraint("source_id", name="uq_channel_source_configs_source"),
        sa.UniqueConstraint("endpoint_id", name="uq_channel_source_configs_endpoint"),
        sa.CheckConstraint(
            "status <> 'configured' OR (hmac_secret_ref IS NOT NULL AND configured_at IS NOT NULL)",
            name="ck_channel_source_configured",
        ),
    )


def downgrade() -> None:
    op.drop_table("channel_source_configs")
