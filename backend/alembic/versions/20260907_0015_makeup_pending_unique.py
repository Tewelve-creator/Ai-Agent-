"""Phase4.3 hotfix: pending makeup unique + review hardening support.

Revision ID: 20260907_0015
Revises: 20260907_0014
Create Date: 2026-09-07
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260907_0015"
down_revision: str | None = "20260907_0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    # 仅允许一条 pending：防并发双提交
    if dialect == "postgresql":
        op.execute(
            sa.text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_attendance_makeup_pending "
                "ON attendance_makeup_requests (owner_id, work_day, punch_type) "
                "WHERE status = 'pending'"
            )
        )
    else:
        # SQLite 等：尽力创建部分唯一索引（3.8+）
        try:
            op.execute(
                sa.text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_attendance_makeup_pending "
                    "ON attendance_makeup_requests (owner_id, work_day, punch_type) "
                    "WHERE status = 'pending'"
                )
            )
        except Exception:  # noqa: BLE001
            pass


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS uq_attendance_makeup_pending"))
