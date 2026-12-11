"""Phase2 security: unique user shift defaults; dedupe.

Revision ID: 20260907_0013
Revises: 20260907_0012
Create Date: 2026-09-07
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260907_0013"
down_revision: str | None = "20260907_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("attendance_user_shift_defaults"):
        return

    # 保留同 (owner_id, effective_from) 最新一条
    op.execute(
        """
        DELETE FROM attendance_user_shift_defaults a
        USING attendance_user_shift_defaults b
        WHERE a.owner_id = b.owner_id
          AND a.effective_from = b.effective_from
          AND a.created_at < b.created_at
        """
    )
    op.execute(
        """
        DELETE FROM attendance_user_shift_defaults a
        USING attendance_user_shift_defaults b
        WHERE a.owner_id = b.owner_id
          AND a.effective_from = b.effective_from
          AND a.created_at = b.created_at
          AND a.id > b.id
        """
    )

    uqs = {uc["name"] for uc in inspector.get_unique_constraints("attendance_user_shift_defaults")}
    indexes = {ix["name"] for ix in inspector.get_indexes("attendance_user_shift_defaults")}
    name = "uq_attendance_user_shift_defaults_owner_from"
    if name not in uqs and name not in indexes:
        op.create_unique_constraint(
            name,
            "attendance_user_shift_defaults",
            ["owner_id", "effective_from"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("attendance_user_shift_defaults"):
        return
    name = "uq_attendance_user_shift_defaults_owner_from"
    uqs = {uc["name"] for uc in inspector.get_unique_constraints("attendance_user_shift_defaults")}
    if name in uqs:
        op.drop_constraint(name, "attendance_user_shift_defaults", type_="unique")
