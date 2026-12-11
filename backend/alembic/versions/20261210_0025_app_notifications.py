"""Add app_notifications table for real-time OA notifications.

Revision ID: 20261210_0025
Revises: 20260910_0024_merge
"""
from alembic import op
import sqlalchemy as sa

revision = "20261210_0025"
down_revision = "20260910_0024_merge"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "app_notifications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("recipient_owner_id", sa.String(36), nullable=False, default=""),
        sa.Column("recipient_role", sa.String(32), nullable=False, default="*"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, default=""),
        sa.Column("kind", sa.String(32), nullable=False, default="oa"),
        sa.Column("link", sa.String(200), nullable=False, default=""),
        sa.Column("flow_id", sa.Integer(), nullable=True),
        sa.Column("read", sa.Boolean(), nullable=False, default=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    for field in ("recipient_owner_id", "recipient_role", "read"):
        op.create_index(f"ix_app_notifications_{field}", "app_notifications", [field])


def downgrade():
    op.drop_table("app_notifications")
