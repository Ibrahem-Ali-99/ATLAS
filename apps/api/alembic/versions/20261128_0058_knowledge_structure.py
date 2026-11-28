"""Add structured knowledge metadata and source locators."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261128_0058"
down_revision = "20261127_0057"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("document_type", sa.String(length=20), nullable=False, server_default="unknown"),
    )
    op.add_column(
        "documents",
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("documents", sa.Column("version_label", sa.String(length=120), nullable=True))
    op.add_column(
        "documents",
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column("chunks", sa.Column("section_path", sa.String(length=500), nullable=True))
    op.add_column("chunks", sa.Column("source_locator", sa.String(length=255), nullable=True))
    op.add_column(
        "chunks",
        sa.Column("chunk_strategy", sa.String(length=32), nullable=False, server_default="fixed"),
    )


def downgrade() -> None:
    op.drop_column("chunks", "chunk_strategy")
    op.drop_column("chunks", "source_locator")
    op.drop_column("chunks", "section_path")
    op.drop_column("documents", "metadata")
    op.drop_column("documents", "version_label")
    op.drop_column("documents", "version_number")
    op.drop_column("documents", "document_type")
