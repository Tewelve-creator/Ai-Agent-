"""Phase4.3: makeup requests + appeals (attendance domain).

Revision ID: 20260907_0014
Revises: 20260907_0013
Create Date: 2026-09-07
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260907_0014"
down_revision: str | None = "20260907_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "attendance_makeup_requests" not in tables:
        op.create_table(
            "attendance_makeup_requests",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("owner_id", sa.String(length=36), nullable=False),
            sa.Column("work_day", sa.String(length=10), nullable=False),
            sa.Column("punch_type", sa.String(length=8), nullable=False, server_default="in"),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False, server_default=""),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
            sa.Column("reviewer_id", sa.String(length=36), nullable=False, server_default=""),
            sa.Column("review_comment", sa.Text(), nullable=False, server_default=""),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("approval_backend", sa.String(length=32), nullable=False, server_default="local"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        )
        op.create_index("ix_attendance_makeup_owner", "attendance_makeup_requests", ["owner_id"])
        op.create_index("ix_attendance_makeup_day", "attendance_makeup_requests", ["work_day"])
        op.create_index("ix_attendance_makeup_status", "attendance_makeup_requests", ["status"])

    if "attendance_appeals" not in tables:
        op.create_table(
            "attendance_appeals",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("owner_id", sa.String(length=36), nullable=False),
            sa.Column("work_day", sa.String(length=10), nullable=False),
            sa.Column("event_id", sa.String(length=36), nullable=False, server_default=""),
            sa.Column("reason", sa.Text(), nullable=False, server_default=""),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
            sa.Column("reviewer_id", sa.String(length=36), nullable=False, server_default=""),
            sa.Column("review_comment", sa.Text(), nullable=False, server_default=""),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        )
        op.create_index("ix_attendance_appeals_owner", "attendance_appeals", ["owner_id"])
        op.create_index("ix_attendance_appeals_day", "attendance_appeals", ["work_day"])
        op.create_index("ix_attendance_appeals_status", "attendance_appeals", ["status"])


def downgrade() -> None:
    op.drop_table("attendance_appeals")
    op.drop_table("attendance_makeup_requests")
