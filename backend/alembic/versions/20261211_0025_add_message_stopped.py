"""Add the assistant message stop marker for production databases.

Revision ID: 20261211_0025
Revises: 20260910_0024_merge
"""
from alembic import op
import sqlalchemy as sa

revision = "20261211_0025"
down_revision = "20260910_0024_merge"
branch_labels = None
depends_on = None

def upgrade():
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("messages"):
        columns = {column["name"] for column in inspector.get_columns("messages")}
        if "stopped" not in columns:
            op.add_column("messages", sa.Column("stopped", sa.Boolean(), nullable=False, server_default=sa.false()))

def downgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("messages")}
    if "stopped" in columns:
        op.drop_column("messages", "stopped")
