"""add RAG document versions and answer feedback

Revision ID: 20260825_0007
Revises: 20260825_0006
Create Date: 2026-08-25
"""

from __future__ import annotations

from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260825_0007"
down_revision: str | None = "20260825_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("documents"):
        op.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS content_hash VARCHAR(64) NOT NULL DEFAULT ''")
        op.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1")
        op.execute("CREATE INDEX IF NOT EXISTS ix_documents_content_hash ON documents (content_hash)")
    if inspector.has_table("rag_query_logs"):
        op.execute("ALTER TABLE rag_query_logs ADD COLUMN IF NOT EXISTS rating INTEGER NOT NULL DEFAULT 0")
        op.execute("ALTER TABLE rag_query_logs ADD COLUMN IF NOT EXISTS feedback TEXT NOT NULL DEFAULT ''")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("rag_query_logs"):
        op.execute("ALTER TABLE rag_query_logs DROP COLUMN IF EXISTS feedback")
        op.execute("ALTER TABLE rag_query_logs DROP COLUMN IF EXISTS rating")
    if inspector.has_table("documents"):
        op.execute("DROP INDEX IF EXISTS ix_documents_content_hash")
        op.execute("ALTER TABLE documents DROP COLUMN IF EXISTS version")
        op.execute("ALTER TABLE documents DROP COLUMN IF EXISTS content_hash")
