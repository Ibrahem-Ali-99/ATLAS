"""Add industry pack state and typed CRM field definitions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261203_0066"
down_revision = "20261203_0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organization_industry_state",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("pack_id", sa.String(length=64), nullable=False),
        sa.Column("pack_version", sa.String(length=16), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("applied_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("dashboard_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["applied_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("organization_id"),
    )
    op.create_table(
        "industry_application_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("pack_id", sa.String(length=64), nullable=False),
        sa.Column("pack_version", sa.String(length=16), nullable=False),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("conflicts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_industry_application_events_organization_id"),
        "industry_application_events",
        ["organization_id"],
    )
    op.create_table(
        "crm_field_definitions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("field_type", sa.String(length=24), nullable=False),
        sa.Column("required", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("pack_id", sa.String(length=64), nullable=True),
        sa.Column("pack_version", sa.String(length=16), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "entity_type", "key", name="uq_crm_field_definitions_org_entity_key"
        ),
        sa.CheckConstraint(
            "entity_type IN ('lead', 'opportunity', 'company')",
            name="ck_crm_field_definitions_entity_type",
        ),
        sa.CheckConstraint(
            "field_type IN ('text', 'long_text', 'number', 'date', 'boolean', 'select', 'multi_select')",
            name="ck_crm_field_definitions_field_type",
        ),
    )
    op.create_index(
        op.f("ix_crm_field_definitions_organization_id"),
        "crm_field_definitions",
        ["organization_id"],
    )
    op.create_table(
        "crm_field_values",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("definition_id", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["definition_id"], ["crm_field_definitions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("definition_id", "entity_id", name="uq_crm_field_values_definition_entity"),
    )
    op.create_index(
        op.f("ix_crm_field_values_organization_id"), "crm_field_values", ["organization_id"]
    )
    op.create_index(op.f("ix_crm_field_values_entity_id"), "crm_field_values", ["entity_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_crm_field_values_entity_id"), table_name="crm_field_values")
    op.drop_index(op.f("ix_crm_field_values_organization_id"), table_name="crm_field_values")
    op.drop_table("crm_field_values")
    op.drop_index(op.f("ix_crm_field_definitions_organization_id"), table_name="crm_field_definitions")
    op.drop_table("crm_field_definitions")
    op.drop_index(
        op.f("ix_industry_application_events_organization_id"),
        table_name="industry_application_events",
    )
    op.drop_table("industry_application_events")
    op.drop_table("organization_industry_state")
