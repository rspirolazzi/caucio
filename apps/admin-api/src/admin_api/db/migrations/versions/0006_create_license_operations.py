"""create license operations and audit log

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-26

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREVIOUS_STATUSES = ("provisioning", "active", "provisioning_failed", "suspended")


def _enum(name: str, *values: str, length: int | None = None) -> sa.Enum:
    options = {} if length is None else {"length": length}
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, **options)


def _replace_status_check(*values: str) -> None:
    op.drop_constraint("tenant_status", "tenants", type_="check")
    allowed = ",".join(f"'{value}'" for value in values)
    op.create_check_constraint("tenant_status", "tenants", f"status IN ({allowed})")


def upgrade() -> None:
    _replace_status_check(*PREVIOUS_STATUSES, "suspending", "reactivating")
    op.add_column("tenants", sa.Column("max_sources", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_tenants_max_sources", "tenants", "max_sources >= 0")

    op.create_table(
        "license_operations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "action", _enum("license_operation_action", "suspend", "reactivate"), nullable=False
        ),
        sa.Column(
            "status",
            _enum("license_operation_status", "queued", "running", "incomplete", "succeeded"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("requested_by", sa.String(length=255), nullable=False),
        sa.Column("last_requested_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "action <> 'suspend' OR reason IS NOT NULL", name="ck_license_operations_reason"
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_license_operations_tenant_created", "license_operations", ["tenant_id", "created_at"]
    )
    op.create_index(
        "uq_license_operations_unfinished",
        "license_operations",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'succeeded'"),
    )

    op.create_table(
        "license_operation_steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column(
            "step_key",
            _enum(
                "license_step_key",
                "keygate_license",
                "ingress_routes",
                "convoy_endpoints",
                "n8n_workflows",
                "medusa_access",
                "health_check",
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            _enum("license_step_status", "pending", "succeeded", "failed"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["operation_id"], ["license_operations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_license_operation_steps_key",
        "license_operation_steps",
        ["operation_id", "step_key"],
        unique=True,
    )

    op.create_table(
        "license_audit_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("operation_id", sa.Uuid(), nullable=True),
        sa.Column(
            "action",
            _enum(
                "license_audit_action", "issue", "suspend", "reactivate", "change_plan", "revoke"
            ),
            nullable=False,
        ),
        sa.Column(
            "outcome",
            _enum(
                "license_audit_outcome",
                "requested",
                "succeeded",
                "incomplete",
                "rejected",
                "failed",
            ),
            nullable=False,
        ),
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["operation_id"], ["license_operations.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_license_audit_log_tenant", "license_audit_log", ["tenant_id", "occurred_at"]
    )
    op.execute(
        """
        CREATE FUNCTION reject_license_audit_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'license_audit_log is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER license_audit_log_append_only
        BEFORE UPDATE OR DELETE ON license_audit_log
        FOR EACH ROW EXECUTE FUNCTION reject_license_audit_change()
        """
    )


def downgrade() -> None:
    op.drop_table("license_audit_log")
    op.execute("DROP FUNCTION reject_license_audit_change()")
    op.drop_table("license_operation_steps")
    op.drop_table("license_operations")
    op.drop_constraint("ck_tenants_max_sources", "tenants", type_="check")
    op.drop_column("tenants", "max_sources")
    # The new states do not exist in the previous version. `suspended` is the safe side: it
    # keeps the tenant blocked until an operator looks at it.
    op.execute(
        "UPDATE tenants SET status = 'suspended' WHERE status IN ('suspending', 'reactivating')"
    )
    _replace_status_check(*PREVIOUS_STATUSES)
