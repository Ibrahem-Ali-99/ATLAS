"""Add workspace lifecycle and restricted platform administration."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261203_0065"
down_revision = "20261201_0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column(
            "lifecycle_status", sa.String(length=16), nullable=False, server_default="active"
        ),
    )
    op.add_column(
        "organizations", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "organizations", sa.Column("suspension_reason", sa.String(length=500), nullable=True)
    )
    op.create_check_constraint(
        "ck_organizations_lifecycle_status",
        "organizations",
        "lifecycle_status IN ('active', 'suspended')",
    )
    op.add_column(
        "organization_invitations",
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "platform_operators",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "granted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("granted_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False, server_default="configured"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["granted_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "platform_admin_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "before_state",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "after_state",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("outcome", sa.String(length=32), nullable=False, server_default="accepted"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_platform_admin_events_created", "platform_admin_events", ["created_at"], unique=False
    )
    op.create_index(
        "ix_platform_admin_events_actor_id", "platform_admin_events", ["actor_id"], unique=False
    )
    op.create_index(
        "ix_platform_admin_events_organization_id",
        "platform_admin_events",
        ["organization_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_platform_admin_events_organization_id", table_name="platform_admin_events")
    op.drop_index("ix_platform_admin_events_actor_id", table_name="platform_admin_events")
    op.drop_index("ix_platform_admin_events_created", table_name="platform_admin_events")
    op.drop_table("platform_admin_events")
    op.drop_table("platform_operators")
    op.drop_column("organization_invitations", "revoked_at")
    op.drop_constraint("ck_organizations_lifecycle_status", "organizations", type_="check")
    op.drop_column("organizations", "suspension_reason")
    op.drop_column("organizations", "suspended_at")
    op.drop_column("organizations", "lifecycle_status")
