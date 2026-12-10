"""Add a distinct action for Studio task approvals."""

from alembic import op

revision = "20261206_0067"
down_revision = "20261203_0066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE approval_action ADD VALUE IF NOT EXISTS 'create_task'")


def downgrade() -> None:
    # Keep the enum label so recorded task approvals retain their original action.
    pass
