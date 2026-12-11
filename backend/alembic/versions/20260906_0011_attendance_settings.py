"""Add attendance_settings + late/early columns on records.

Revision ID: 20260906_0011
Revises: 20260906_0010
Create Date: 2026-09-06
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260906_0011"
down_revision: str | None = "20260906_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JsonType = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("attendance_settings"):
        op.create_table(
            "attendance_settings",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False, server_default="默认考勤规则"),
            sa.Column("timezone", sa.String(64), nullable=False, server_default="Asia/Shanghai"),
            sa.Column("workdays", JsonType, nullable=False, server_default=sa.text("'[1,2,3,4,5]'::jsonb")),
            sa.Column("work_start", sa.String(8), nullable=False, server_default="09:00"),
            sa.Column("work_end", sa.String(8), nullable=False, server_default="18:00"),
            sa.Column("late_grace_minutes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("early_leave_grace_minutes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("punch_in_window_start", sa.String(8), nullable=False, server_default="06:00"),
            sa.Column("punch_in_window_end", sa.String(8), nullable=False, server_default="12:00"),
            sa.Column("punch_out_window_start", sa.String(8), nullable=False, server_default="16:00"),
            sa.Column("punch_out_window_end", sa.String(8), nullable=False, server_default="23:59"),
            sa.Column("max_punch_in_per_day", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("max_punch_out_per_day", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            comment="轻量考勤规则配置",
        )

    if inspector.has_table("attendance_records"):
        cols = {c["name"] for c in inspector.get_columns("attendance_records")}
        if "is_late" not in cols:
            op.add_column(
                "attendance_records",
                sa.Column("is_late", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            )
        if "is_early_leave" not in cols:
            op.add_column(
                "attendance_records",
                sa.Column("is_early_leave", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            )
        if "time_status" not in cols:
            op.add_column(
                "attendance_records",
                sa.Column("time_status", sa.String(32), nullable=False, server_default="on_time"),
            )

    op.execute(
        """
        INSERT INTO attendance_settings (
          id, name, timezone, workdays, work_start, work_end,
          late_grace_minutes, early_leave_grace_minutes,
          punch_in_window_start, punch_in_window_end,
          punch_out_window_start, punch_out_window_end,
          max_punch_in_per_day, max_punch_out_per_day, enabled
        ) VALUES (
          '00000000-0000-4000-8000-000000000010',
          '默认考勤规则',
          'Asia/Shanghai',
          '[1,2,3,4,5]'::jsonb,
          '09:00',
          '18:00',
          0,
          0,
          '06:00',
          '12:00',
          '16:00',
          '23:59',
          1,
          1,
          true
        )
        ON CONFLICT (id) DO NOTHING
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("attendance_records"):
        cols = {c["name"] for c in inspector.get_columns("attendance_records")}
        for name in ("time_status", "is_early_leave", "is_late"):
            if name in cols:
                op.drop_column("attendance_records", name)
    if inspector.has_table("attendance_settings"):
        op.drop_table("attendance_settings")
