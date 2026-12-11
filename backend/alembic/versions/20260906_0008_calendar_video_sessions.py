"""add calendar video sessions history

Revision ID: 20260910_0023_calendar_video_sessions
Revises: 20260825_0007
Create Date: 2026-09-06
"""

from __future__ import annotations

from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260910_0023cvs"
down_revision: str | None = "20260825_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("calendar_video_sessions"):
        return
    op.create_table(
        "calendar_video_sessions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("owner_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("title", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("room_name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("event_id", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("recording_key", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("account_email", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_calendar_video_sessions_owner_id", "calendar_video_sessions", ["owner_id"])
    op.create_index("ix_calendar_video_sessions_room_name", "calendar_video_sessions", ["room_name"])
    op.create_index("ix_calendar_video_sessions_event_id", "calendar_video_sessions", ["event_id"])
    op.create_index(
        "ix_calendar_video_sessions_account_email", "calendar_video_sessions", ["account_email"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("calendar_video_sessions"):
        return
    op.drop_index("ix_calendar_video_sessions_account_email", table_name="calendar_video_sessions")
    op.drop_index("ix_calendar_video_sessions_event_id", table_name="calendar_video_sessions")
    op.drop_index("ix_calendar_video_sessions_room_name", table_name="calendar_video_sessions")
    op.drop_index("ix_calendar_video_sessions_owner_id", table_name="calendar_video_sessions")
    op.drop_table("calendar_video_sessions")
