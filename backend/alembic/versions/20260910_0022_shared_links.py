"""Add typed project links between workspace artifacts.

Revision ID: 20260910_0022
Revises: 20260910_0021
"""
from alembic import op
import sqlalchemy as sa

revision = "20260910_0022"
down_revision = "20260910_0021"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "shared_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
        sa.Column("source_type", sa.String(24), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=False),
        sa.Column("target_type", sa.String(24), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=False),
        sa.Column("relation", sa.String(32), nullable=False),
        sa.Column("note", sa.String(300), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("space_id", "source_type", "source_id", "target_type", "target_id", name="uq_shared_link"),
    )
    for field in ("space_id", "source_type", "source_id", "target_type", "target_id"):
        op.create_index(f"ix_shared_links_{field}", "shared_links", [field])


def downgrade():
    op.drop_table("shared_links")
