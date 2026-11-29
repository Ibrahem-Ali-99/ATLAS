"""Persist login throttling across API restarts and instances."""

import sqlalchemy as sa

from alembic import op

revision = "20261129_0059"
down_revision = "20261128_0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "login_rate_limits",
        sa.Column("bucket_key", sa.String(length=400), nullable=False),
        sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("bucket_key"),
    )
    op.create_index("ix_login_rate_limits_updated_at", "login_rate_limits", ["updated_at"])


def downgrade() -> None:
    op.drop_index("ix_login_rate_limits_updated_at", table_name="login_rate_limits")
    op.drop_table("login_rate_limits")
