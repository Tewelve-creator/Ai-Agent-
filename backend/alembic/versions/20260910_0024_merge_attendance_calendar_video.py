"""merge attendance head and calendar video sessions branch

Revision ID: 20260910_0024_merge
Revises: 20260910_0022, 20260910_0023_calendar_video_sessions
Create Date: 2026-09-10
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op  # noqa: F401
import sqlalchemy as sa  # noqa: F401

revision: str = "20260910_0024_merge"
down_revision: Union[str, Sequence[str], None] = (
    "20260910_0022",
    "20260910_0023cvs",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass