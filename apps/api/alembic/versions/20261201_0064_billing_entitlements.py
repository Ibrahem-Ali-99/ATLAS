"""Add authoritative subscription lifecycle and usage ledger state."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261201_0064"
down_revision = "20261130_0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "organization_subscriptions",
        sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "organization_subscriptions", sa.Column("scheduled_plan_code", sa.String(32), nullable=True)
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("scheduled_billing_interval", sa.String(16), nullable=True),
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("scheduled_change_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_subscriptions", sa.Column("pending_plan_code", sa.String(32), nullable=True)
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("pending_billing_interval", sa.String(16), nullable=True),
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("pending_checkout_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("usage_period_start", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("usage_period_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("last_provider_event_created_at", sa.Integer(), nullable=True),
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("last_provider_event_id", sa.String(200), nullable=True),
    )
    op.execute(
        """
        UPDATE organization_subscriptions
        SET usage_period_start = date_trunc('month', COALESCE(current_period_start, now()) AT TIME ZONE 'UTC') AT TIME ZONE 'UTC',
            usage_period_end = (date_trunc('month', COALESCE(current_period_start, now()) AT TIME ZONE 'UTC') + interval '1 month') AT TIME ZONE 'UTC'
        WHERE usage_period_start IS NULL OR usage_period_end IS NULL
        """
    )
    op.alter_column("organization_subscriptions", "cancel_at_period_end", server_default=None)

    op.create_table(
        "billing_usage_ledger",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("event_key", sa.String(length=200), nullable=False),
        sa.Column("logical_operation_id", sa.String(length=200), nullable=True),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column(
            "provenance",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("quantity > 0", name="ck_billing_usage_ledger_quantity_positive"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_key", name="uq_billing_usage_ledger_event_key"),
    )
    op.create_index(
        "ix_billing_usage_ledger_organization_id",
        "billing_usage_ledger",
        ["organization_id"],
    )
    op.create_index(
        "ix_billing_usage_ledger_org_resource_period",
        "billing_usage_ledger",
        ["organization_id", "resource_type", "period_start", "state"],
    )


def downgrade() -> None:
    op.drop_index("ix_billing_usage_ledger_org_resource_period", table_name="billing_usage_ledger")
    op.drop_index("ix_billing_usage_ledger_organization_id", table_name="billing_usage_ledger")
    op.drop_table("billing_usage_ledger")
    for column in (
        "last_provider_event_id",
        "last_provider_event_created_at",
        "usage_period_end",
        "usage_period_start",
        "pending_checkout_at",
        "pending_billing_interval",
        "pending_plan_code",
        "scheduled_change_at",
        "scheduled_billing_interval",
        "scheduled_plan_code",
        "cancel_at_period_end",
    ):
        op.drop_column("organization_subscriptions", column)
