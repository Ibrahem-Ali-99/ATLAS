"""Add self-service account and workspace lifecycle state."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261130_0063"
down_revision = "20261129_0062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute("UPDATE users SET email_verified_at = created_at WHERE email_verified_at IS NULL")

    op.add_column("organization_setup", sa.Column("team_size_range", sa.String(32), nullable=True))
    op.add_column(
        "organization_setup",
        sa.Column("locale", sa.String(16), nullable=False, server_default="en-US"),
    )
    op.add_column(
        "organization_setup",
        sa.Column("default_currency", sa.String(3), nullable=False, server_default="USD"),
    )
    op.add_column(
        "organization_setup",
        sa.Column(
            "goals",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.alter_column("organization_setup", "locale", server_default=None)
    op.alter_column("organization_setup", "default_currency", server_default=None)
    op.alter_column("organization_setup", "goals", server_default=None)

    op.create_table(
        "email_verification_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_email_verification_tokens_hash"),
    )
    op.create_index(
        "ix_email_verification_tokens_user_id",
        "email_verification_tokens",
        ["user_id"],
    )
    op.create_table(
        "organization_provisioning_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", name="uq_org_provisioning_organization"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_org_provisioning_user_idempotency"),
    )
    op.create_index(
        "ix_organization_provisioning_requests_user_id",
        "organization_provisioning_requests",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_organization_provisioning_requests_user_id",
        table_name="organization_provisioning_requests",
    )
    op.drop_table("organization_provisioning_requests")
    op.drop_index("ix_email_verification_tokens_user_id", table_name="email_verification_tokens")
    op.drop_table("email_verification_tokens")
    op.drop_column("organization_setup", "goals")
    op.drop_column("organization_setup", "default_currency")
    op.drop_column("organization_setup", "locale")
    op.drop_column("organization_setup", "team_size_range")
    op.drop_column("users", "email_verified_at")
