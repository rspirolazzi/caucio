"""create operators, activity and channel changes

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHANNELS = ("pedidosya", "rappi", "mercado_libre", "glovo", "uber_eats", "cabify")


def _enum(name: str, *values: str, length: int) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=length)


def _time(name: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "operators",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", _enum("operator_role", "admin", "read", length=16), nullable=False),
        sa.Column(
            "status", _enum("operator_status", "active", "disabled", length=16), nullable=False
        ),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("must_change_password", sa.Boolean(), nullable=False),
        _time("password_expires_at", nullable=True),
        sa.Column("mfa_secret", sa.Text(), nullable=True),
        _time("mfa_confirmed_at", nullable=True),
        sa.Column("mfa_last_step", sa.BigInteger(), nullable=True),
        sa.Column("failed_attempts", sa.Integer(), nullable=False),
        _time("locked_until", nullable=True),
        _time("last_login_at", nullable=True),
        _time("created_at"),
        _time("updated_at"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
    )

    op.create_table(
        "operator_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "stage", _enum("operator_session_stage", "setup", "active", length=16), nullable=False
        ),
        _time("created_at"),
        _time("last_activity_at"),
        _time("expires_at"),
        _time("revoked_at", nullable=True),
        sa.ForeignKeyConstraint(["operator_id"], ["operators.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_operator_sessions_operator", "operator_sessions", ["operator_id"])

    op.create_table(
        "operator_recovery_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        _time("used_at", nullable=True),
        sa.ForeignKeyConstraint(["operator_id"], ["operators.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_operator_recovery_codes_hash",
        "operator_recovery_codes",
        ["operator_id", "code_hash"],
        unique=True,
    )

    op.create_table(
        "operator_activity",
        sa.Column("id", sa.Uuid(), nullable=False),
        _time("occurred_at"),
        sa.Column("actor", sa.String(length=255), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=True),
        sa.Column(
            "target_type",
            _enum("operator_activity_target", "channel", "panel_user", "operator", length=32),
            nullable=True,
        ),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column(
            "outcome",
            _enum(
                "operator_activity_outcome",
                "succeeded",
                "accepted",
                "rejected",
                "failed",
                length=16,
            ),
            nullable=True,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "reference_type",
            _enum(
                "operator_activity_reference",
                "license_operation",
                "channel_change",
                "provisioning_attempt",
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("reference_id", sa.Uuid(), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_operator_activity_occurred", "operator_activity", ["occurred_at", "id"])
    op.create_index("ix_operator_activity_tenant", "operator_activity", ["tenant_id", "occurred_at"])
    op.create_index("ix_operator_activity_actor", "operator_activity", ["actor", "occurred_at"])
    # The outcome is written once. What was unknown before the action can come with it.
    op.execute(
        """
        CREATE FUNCTION reject_operator_activity_change() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'UPDATE'
                AND OLD.outcome IS NULL AND NEW.outcome IS NOT NULL
                AND (OLD.id, OLD.occurred_at, OLD.actor, OLD.action, OLD.correlation_id)
                    IS NOT DISTINCT FROM
                    (NEW.id, NEW.occurred_at, NEW.actor, NEW.action, NEW.correlation_id)
                AND (OLD.tenant_id IS NULL OR OLD.tenant_id IS NOT DISTINCT FROM NEW.tenant_id)
                AND (OLD.target_type IS NULL
                    OR OLD.target_type IS NOT DISTINCT FROM NEW.target_type)
                AND (OLD.target_id IS NULL OR OLD.target_id IS NOT DISTINCT FROM NEW.target_id)
            THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'operator_activity is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER operator_activity_append_only
        BEFORE UPDATE OR DELETE ON operator_activity
        FOR EACH ROW EXECUTE FUNCTION reject_operator_activity_change()
        """
    )

    op.create_table(
        "channel_changes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "channel", _enum("channel_change_channel", *CHANNELS, length=32), nullable=False
        ),
        sa.Column(
            "action", _enum("channel_change_action", "add", "remove", length=16), nullable=False
        ),
        sa.Column(
            "status",
            _enum(
                "channel_change_status",
                "queued",
                "running",
                "incomplete",
                "succeeded",
                "cancelled",
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("failed_step", sa.String(length=32), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("requested_by", sa.String(length=255), nullable=False),
        sa.Column("last_requested_by", sa.String(length=255), nullable=False),
        _time("created_at"),
        _time("updated_at"),
        _time("finished_at", nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_channel_changes_tenant_created", "channel_changes", ["tenant_id", "created_at"]
    )
    op.create_index(
        "uq_channel_changes_unfinished",
        "channel_changes",
        ["tenant_id", "channel"],
        unique=True,
        postgresql_where=sa.text("status NOT IN ('succeeded', 'cancelled')"),
    )
    op.add_column(
        "channel_source_configs", sa.Column("template_version", sa.String(length=64), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("channel_source_configs", "template_version")
    op.drop_table("channel_changes")
    op.drop_table("operator_activity")
    op.execute("DROP FUNCTION reject_operator_activity_change()")
    op.drop_table("operator_recovery_codes")
    op.drop_table("operator_sessions")
    op.drop_table("operators")
