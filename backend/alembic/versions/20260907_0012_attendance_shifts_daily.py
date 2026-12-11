"""Phase2: attendance shifts, user defaults, daily summary.

Revision ID: 20260907_0012
Revises: 20260906_0011
Create Date: 2026-09-07
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260907_0012"
down_revision: str | None = "20260906_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SHIFT_STANDARD = "00000000-0000-4000-8000-000000000021"
SHIFT_EARLY = "00000000-0000-4000-8000-000000000022"
SHIFT_LATE = "00000000-0000-4000-8000-000000000023"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("attendance_shifts"):
        op.create_table(
            "attendance_shifts",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("code", sa.String(32), nullable=False),
            sa.Column("name", sa.String(64), nullable=False),
            sa.Column("work_start", sa.String(8), nullable=False),
            sa.Column("work_end", sa.String(8), nullable=False),
            sa.Column("late_grace_minutes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("early_leave_grace_minutes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("punch_in_window_start", sa.String(8), nullable=False),
            sa.Column("punch_in_window_end", sa.String(8), nullable=False),
            sa.Column("punch_out_window_start", sa.String(8), nullable=False),
            sa.Column("punch_out_window_end", sa.String(8), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            comment="考勤班次模板",
        )
        op.create_index("ix_attendance_shifts_code", "attendance_shifts", ["code"], unique=True)

    if not inspector.has_table("attendance_user_shift_defaults"):
        op.create_table(
            "attendance_user_shift_defaults",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("owner_id", sa.String(36), nullable=False),
            sa.Column("shift_id", sa.String(36), nullable=False),
            sa.Column("effective_from", sa.String(10), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            comment="员工默认班次归属",
        )
        op.create_index("ix_attendance_user_shift_defaults_owner_id", "attendance_user_shift_defaults", ["owner_id"])
        op.create_index("ix_attendance_user_shift_defaults_shift_id", "attendance_user_shift_defaults", ["shift_id"])
        op.create_index(
            "ix_attendance_user_shift_defaults_effective_from",
            "attendance_user_shift_defaults",
            ["effective_from"],
        )

    if not inspector.has_table("attendance_daily"):
        op.create_table(
            "attendance_daily",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("owner_id", sa.String(36), nullable=False),
            sa.Column("work_day", sa.String(10), nullable=False),
            sa.Column("shift_id", sa.String(36), nullable=False),
            sa.Column("check_in_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("check_out_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("work_minutes", sa.Integer(), nullable=True),
            sa.Column("late_minutes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("early_leave_minutes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_late", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("is_early_leave", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
            sa.Column("calculated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.UniqueConstraint("owner_id", "work_day", name="uq_attendance_daily_owner_day"),
            comment="考勤日汇总",
        )
        op.create_index("ix_attendance_daily_owner_id", "attendance_daily", ["owner_id"])
        op.create_index("ix_attendance_daily_work_day", "attendance_daily", ["work_day"])
        op.create_index("ix_attendance_daily_shift_id", "attendance_daily", ["shift_id"])
        op.create_index("ix_attendance_daily_status", "attendance_daily", ["status"])

    if inspector.has_table("attendance_records"):
        cols = {c["name"] for c in inspector.get_columns("attendance_records")}
        if "shift_id" not in cols:
            op.add_column("attendance_records", sa.Column("shift_id", sa.String(36), nullable=True))
            op.create_index("ix_attendance_records_shift_id", "attendance_records", ["shift_id"])

    op.execute(
        f"""
        INSERT INTO attendance_shifts (
          id, code, name, work_start, work_end,
          late_grace_minutes, early_leave_grace_minutes,
          punch_in_window_start, punch_in_window_end,
          punch_out_window_start, punch_out_window_end, enabled
        ) VALUES
        (
          '{SHIFT_STANDARD}', 'standard', '标准班', '09:00', '18:00',
          0, 0, '06:00', '12:00', '16:00', '23:59', true
        ),
        (
          '{SHIFT_EARLY}', 'early', '早班', '07:00', '15:00',
          0, 0, '05:00', '10:00', '14:00', '20:00', true
        ),
        (
          '{SHIFT_LATE}', 'late', '晚班', '15:00', '23:00',
          0, 0, '12:00', '18:00', '21:00', '23:59', true
        )
        ON CONFLICT (id) DO NOTHING
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("attendance_records"):
        cols = {c["name"] for c in inspector.get_columns("attendance_records")}
        if "shift_id" in cols:
            op.drop_index("ix_attendance_records_shift_id", table_name="attendance_records")
            op.drop_column("attendance_records", "shift_id")
    for table in ("attendance_daily", "attendance_user_shift_defaults", "attendance_shifts"):
        if inspector.has_table(table):
            op.drop_table(table)
