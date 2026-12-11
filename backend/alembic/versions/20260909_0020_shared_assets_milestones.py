"""Add workspace-shared files and project milestones."""
from alembic import op
import sqlalchemy as sa

revision = "20260909_0020"
down_revision = "20260909_0019"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("shared_assets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
        sa.Column("filename", sa.String(180), nullable=False),
        sa.Column("object_key", sa.String(500), nullable=False, unique=True),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("uploader", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_shared_assets_space_id", "shared_assets", ["space_id"])
    op.create_table("shared_milestones",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("due_date", sa.String(10), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_shared_milestones_space_id", "shared_milestones", ["space_id"])


def downgrade():
    op.drop_table("shared_milestones")
    op.drop_table("shared_assets")
