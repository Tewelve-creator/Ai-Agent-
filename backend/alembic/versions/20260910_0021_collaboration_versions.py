"""Add immutable checkpoints for shared documents and spreadsheets.

Revision ID: 20260910_0021
Revises: 20260909_0020
"""
from alembic import op
import sqlalchemy as sa


revision = "20260910_0021"
down_revision = "20260909_0020"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("shared_spreadsheets"):
        op.create_table(
            "shared_spreadsheets",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
            sa.Column("title", sa.String(160), nullable=False),
            sa.Column("data", sa.Text(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("created_by", sa.String(36), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_shared_spreadsheets_space_id", "shared_spreadsheets", ["space_id"])

    op.create_table(
        "shared_document_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("shared_documents.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("saved_by", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("document_id", "version", name="uq_shared_document_version"),
    )
    op.create_index("ix_shared_document_versions_space_id", "shared_document_versions", ["space_id"])
    op.create_index("ix_shared_document_versions_document_id", "shared_document_versions", ["document_id"])
    op.create_table(
        "shared_spreadsheet_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("space_id", sa.String(36), sa.ForeignKey("shared_spaces.id"), nullable=False),
        sa.Column("spreadsheet_id", sa.String(36), sa.ForeignKey("shared_spreadsheets.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
        sa.Column("saved_by", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("spreadsheet_id", "version", name="uq_shared_spreadsheet_version"),
    )
    op.create_index("ix_shared_spreadsheet_versions_space_id", "shared_spreadsheet_versions", ["space_id"])
    op.create_index("ix_shared_spreadsheet_versions_spreadsheet_id", "shared_spreadsheet_versions", ["spreadsheet_id"])


def downgrade():
    op.drop_table("shared_spreadsheet_versions")
    op.drop_table("shared_document_versions")
