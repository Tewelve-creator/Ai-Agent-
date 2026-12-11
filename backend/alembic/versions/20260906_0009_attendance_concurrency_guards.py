"""attendance concurrency guards: punch_day unique + one active biometric

Revision ID: 20260906_0009
Revises: 20260906_0008
Create Date: 2026-09-06
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260906_0009"
down_revision: str | None = "20260906_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("attendance_records"):
        cols = {c["name"] for c in inspector.get_columns("attendance_records")}
        if "punch_day" not in cols:
            op.add_column(
                "attendance_records",
                sa.Column("punch_day", sa.String(10), nullable=True),
            )
        # backfill YYYY-MM-DD：与业务 _punch_day 一致，按 Asia/Shanghai 日历日
        op.execute(
            """
            UPDATE attendance_records
            SET punch_day = to_char(
              timezone('Asia/Shanghai', punched_at::timestamptz),
              'YYYY-MM-DD'
            )
            WHERE punch_day IS NULL OR punch_day = ''
            """
        )
        # drop duplicate success rows keep earliest id
        op.execute(
            """
            DELETE FROM attendance_records a
            USING attendance_records b
            WHERE a.punch_day IS NOT NULL
              AND a.owner_id = b.owner_id
              AND a.punch_type = b.punch_type
              AND a.punch_day = b.punch_day
              AND a.ctid < b.ctid
            """
        )
        op.execute(
            """
            ALTER TABLE attendance_records
            ALTER COLUMN punch_day SET NOT NULL
            """
        )
        op.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_attendance_records_owner_type_day
            ON attendance_records (owner_id, punch_type, punch_day)
            """
        )

    if inspector.has_table("biometric_profiles"):
        # keep newest active per owner+modality
        op.execute(
            """
            UPDATE biometric_profiles p
            SET status = 'inactive'
            WHERE p.status = 'active'
              AND EXISTS (
                SELECT 1 FROM biometric_profiles q
                WHERE q.owner_id = p.owner_id
                  AND q.modality = p.modality
                  AND q.status = 'active'
                  AND q.enrolled_at > p.enrolled_at
              )
            """
        )
        op.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_biometric_profiles_owner_modality_active
            ON biometric_profiles (owner_id, modality)
            WHERE status = 'active'
            """
        )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_attendance_records_owner_type_day")
    op.execute("DROP INDEX IF EXISTS uq_biometric_profiles_owner_modality_active")
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("attendance_records"):
        cols = {c["name"] for c in inspector.get_columns("attendance_records")}
        if "punch_day" in cols:
            op.drop_column("attendance_records", "punch_day")
