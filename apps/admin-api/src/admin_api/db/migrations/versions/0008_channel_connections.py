"""create channel connections

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-30

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHANNELS = ("pedidosya", "rappi", "mercado_libre", "glovo", "uber_eats", "cabify")


def _enum(name: str, *values: str, length: int) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=length)


def _time(name: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _allow_actions(*actions: str) -> None:
    op.drop_constraint("channel_change_action", "channel_changes", type_="check")
    values = ", ".join(f"'{action}'" for action in actions)
    op.create_check_constraint(
        "channel_change_action", "channel_changes", f"action IN ({values})"
    )


def upgrade() -> None:
    op.create_table(
        "channel_connections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "channel", _enum("channel_connection_channel", *CHANNELS, length=32), nullable=False
        ),
        sa.Column(
            "environment",
            _enum("channel_connection_environment", "sandbox", "production", length=16),
            nullable=False,
        ),
        sa.Column("country", sa.CHAR(length=2), nullable=False),
        sa.Column("store_id", sa.String(length=64), nullable=False),
        sa.Column("chain_id", sa.String(length=64), nullable=True),
        sa.Column("credentials_ref", sa.String(length=255), nullable=False),
        sa.Column("webhook_secrets_ref", sa.String(length=255), nullable=True),
        sa.Column(
            "status",
            _enum(
                "channel_connection_status",
                "connecting",
                "connected",
                "credentials_rejected",
                length=24,
            ),
            nullable=False,
        ),
        _time("checked_at", nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        _time("reconciled_until", nullable=True),
        _time("configured_at"),
        _time("created_at"),
        _time("updated_at"),
        sa.CheckConstraint(
            "channel IN ('rappi', 'pedidosya')", name="ck_channel_connections_channel"
        ),
        sa.CheckConstraint(
            "(channel = 'pedidosya') = (chain_id IS NOT NULL)", name="ck_channel_connections_chain"
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_channel_connections_tenant_channel",
        "channel_connections",
        ["tenant_id", "channel"],
        unique=True,
    )
    op.create_index(
        "uq_channel_connections_store",
        "channel_connections",
        ["channel", "environment", "store_id"],
        unique=True,
    )
    _allow_actions("add", "remove", "connect", "disconnect")


def downgrade() -> None:
    # The previous version cannot represent them, nor the connections that they changed.
    op.execute("DELETE FROM channel_changes WHERE action IN ('connect', 'disconnect')")
    _allow_actions("add", "remove")
    op.drop_table("channel_connections")
