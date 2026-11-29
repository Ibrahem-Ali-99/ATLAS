"""Add the proactive Intelligence Center records and detector configuration."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261129_0060"
down_revision = "20261129_0059"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.alter_column("leads", "owner_user_id", existing_type=sa.Uuid(), nullable=True)
    op.create_table(
        "intelligence_insights",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("detector_id", sa.String(length=80), nullable=False),
        sa.Column("category", sa.String(length=24), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("affected_entities", JSONB, nullable=False),
        sa.Column("metrics", JSONB, nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("detector_version", sa.String(length=32), nullable=False),
        sa.Column("first_detected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("lifecycle_state", sa.String(length=16), nullable=False),
        sa.Column("deduplication_key", sa.String(length=300), nullable=False),
        sa.Column("suggested_investigation", sa.String(length=500), nullable=False),
        sa.Column("proposal_type", sa.String(length=80), nullable=True),
        sa.Column("acknowledged_by", sa.Uuid(), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_by", sa.Uuid(), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_reason", sa.String(length=500), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["acknowledged_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["dismissed_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "deduplication_key", name="uq_intelligence_insight_dedup"),
    )
    op.create_index("ix_intelligence_insights_org_state", "intelligence_insights", ["organization_id", "lifecycle_state"])
    op.create_index("ix_intelligence_insights_org_severity", "intelligence_insights", ["organization_id", "severity"])
    op.create_index("ix_intelligence_insights_org_detector", "intelligence_insights", ["organization_id", "detector_id"])
    op.create_index("ix_intelligence_insights_organization_id", "intelligence_insights", ["organization_id"])

    op.create_table(
        "intelligence_insight_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("insight_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("detail", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["insight_id"], ["intelligence_insights.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_intelligence_insight_events_organization_id", "intelligence_insight_events", ["organization_id"])
    op.create_index("ix_intelligence_insight_events_insight", "intelligence_insight_events", ["insight_id", "created_at"])

    op.create_table(
        "intelligence_detector_configs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("detector_id", sa.String(length=80), nullable=False),
        sa.Column("settings", JSONB, nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "detector_id", name="uq_intelligence_detector_config"),
    )
    op.create_index("ix_intelligence_detector_configs_organization_id", "intelligence_detector_configs", ["organization_id"])

    op.create_table(
        "intelligence_detection_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("trigger", sa.String(length=32), nullable=False),
        sa.Column("evaluated_records", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_insights", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated_insights", sa.Integer(), server_default="0", nullable=False),
        sa.Column("resolved_insights", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_intelligence_detection_runs_organization_id", "intelligence_detection_runs", ["organization_id"])
    op.create_index("ix_intelligence_detection_runs_org_started", "intelligence_detection_runs", ["organization_id", "started_at"])


def downgrade() -> None:
    op.drop_index("ix_intelligence_detection_runs_org_started", table_name="intelligence_detection_runs")
    op.drop_index("ix_intelligence_detection_runs_organization_id", table_name="intelligence_detection_runs")
    op.drop_table("intelligence_detection_runs")
    op.drop_index("ix_intelligence_detector_configs_organization_id", table_name="intelligence_detector_configs")
    op.drop_table("intelligence_detector_configs")
    op.drop_index("ix_intelligence_insight_events_insight", table_name="intelligence_insight_events")
    op.drop_index("ix_intelligence_insight_events_organization_id", table_name="intelligence_insight_events")
    op.drop_table("intelligence_insight_events")
    op.drop_index("ix_intelligence_insights_organization_id", table_name="intelligence_insights")
    op.drop_index("ix_intelligence_insights_org_detector", table_name="intelligence_insights")
    op.drop_index("ix_intelligence_insights_org_severity", table_name="intelligence_insights")
    op.drop_index("ix_intelligence_insights_org_state", table_name="intelligence_insights")
    op.drop_table("intelligence_insights")
    op.alter_column("leads", "owner_user_id", existing_type=sa.Uuid(), nullable=False)
