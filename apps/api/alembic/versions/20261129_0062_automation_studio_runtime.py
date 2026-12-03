"""Add durable execution state for Automation Studio published versions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261129_0062"
down_revision = "20261129_0061"
branch_labels = None
depends_on = None
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "automation_studio_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("trigger_type", sa.String(length=40), nullable=False),
        sa.Column("trigger_input", JSONB, nullable=False),
        sa.Column("initiated_by", sa.Uuid(), nullable=True),
        sa.Column("authorization_principal", sa.String(length=80), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("current_node_id", sa.String(length=80), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("causal_chain_id", sa.String(length=128), nullable=False),
        sa.Column("causal_depth", sa.Integer(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("max_steps", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_owner", sa.String(length=120), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_id", sa.Uuid(), nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("cancellation_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workflow_id"], ["automation_studio_workflows.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_id"], ["automation_studio_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["initiated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_automation_studio_runs_idempotency"),
    )
    op.create_index("ix_automation_studio_runs_organization_id", "automation_studio_runs", ["organization_id"])
    op.create_index("ix_automation_studio_runs_org_created", "automation_studio_runs", ["organization_id", "created_at"])
    op.create_index("ix_automation_studio_runs_state", "automation_studio_runs", ["state", "next_attempt_at"])

    op.create_table(
        "automation_studio_steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.String(length=80), nullable=False),
        sa.Column("node_type", sa.String(length=80), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("input", JSONB, nullable=False),
        sa.Column("output", JSONB, nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=True),
        sa.Column("lease_owner", sa.String(length=120), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["automation_studio_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "node_id", name="uq_automation_studio_steps_run_node"),
    )
    op.create_index("ix_automation_studio_steps_organization_id", "automation_studio_steps", ["organization_id"])
    op.create_index("ix_automation_studio_steps_run_state", "automation_studio_steps", ["run_id", "state"])

    op.alter_column("approvals", "run_id", existing_type=sa.Uuid(), nullable=True)
    op.add_column("approvals", sa.Column("automation_run_id", sa.Uuid(), nullable=True))
    op.create_index("ix_approvals_automation_run_id", "approvals", ["automation_run_id"])
    op.create_unique_constraint(
        "uq_approvals_automation_run_position", "approvals", ["automation_run_id", "position"]
    )
    op.create_check_constraint(
        "ck_approvals_one_run_parent",
        "approvals",
        "(run_id IS NOT NULL) <> (automation_run_id IS NOT NULL)",
    )
    op.create_foreign_key(
        "fk_approvals_automation_run_id",
        "approvals",
        "automation_studio_runs",
        ["automation_run_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_approvals_automation_run_id", "approvals", type_="foreignkey")
    op.drop_constraint("ck_approvals_one_run_parent", "approvals", type_="check")
    op.drop_constraint("uq_approvals_automation_run_position", "approvals", type_="unique")
    op.drop_index("ix_approvals_automation_run_id", table_name="approvals")
    op.drop_column("approvals", "automation_run_id")
    op.alter_column("approvals", "run_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_index("ix_automation_studio_steps_run_state", table_name="automation_studio_steps")
    op.drop_index("ix_automation_studio_steps_organization_id", table_name="automation_studio_steps")
    op.drop_table("automation_studio_steps")
    op.drop_index("ix_automation_studio_runs_state", table_name="automation_studio_runs")
    op.drop_index("ix_automation_studio_runs_org_created", table_name="automation_studio_runs")
    op.drop_index("ix_automation_studio_runs_organization_id", table_name="automation_studio_runs")
    op.drop_table("automation_studio_runs")
