"""Shared workspaces, membership, tasks and activity."""
from alembic import op
import sqlalchemy as sa

revision = "20260909_0018"
down_revision = "20260908_0017"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("shared_spaces",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("invite_code", sa.String(80), nullable=False, unique=True),
        sa.Column("invite_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_shared_spaces_owner_id", "shared_spaces", ["owner_id"])
    op.create_table("shared_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.UniqueConstraint("space_id", "owner_id", name="uq_shared_member"))
    op.create_index("ix_shared_members_space_id", "shared_members", ["space_id"])
    op.create_index("ix_shared_members_owner_id", "shared_members", ["owner_id"])
    op.create_table("shared_tasks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("assignee_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("due_date", sa.String(10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_shared_tasks_space_id", "shared_tasks", ["space_id"])
    op.create_table("shared_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
        sa.Column("task_id", sa.String(36), nullable=False),
        sa.Column("author", sa.String(80), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_shared_messages_space_id", "shared_messages", ["space_id"])
    op.create_index("ix_shared_messages_task_id", "shared_messages", ["task_id"])


def downgrade():
    for name in ("shared_messages", "shared_tasks", "shared_members", "shared_spaces"):
        op.drop_table(name)
