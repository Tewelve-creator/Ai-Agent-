"""Add collaborative workspace documents and document-scoped comments."""
from alembic import op
import sqlalchemy as sa

revision = "20260909_0019"
down_revision = "20260909_0018"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("shared_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_shared_documents_space_id", "shared_documents", ["space_id"])
    op.add_column("shared_messages", sa.Column("document_id", sa.String(36), nullable=False, server_default=""))
    op.create_index("ix_shared_messages_document_id", "shared_messages", ["document_id"])


def downgrade():
    op.drop_index("ix_shared_messages_document_id", table_name="shared_messages")
    op.drop_column("shared_messages", "document_id")
    op.drop_table("shared_documents")
