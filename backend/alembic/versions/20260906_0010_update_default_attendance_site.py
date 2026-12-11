"""Update default attendance geofence to Baoding Institute of Technology East Campus.

Revision ID: 20260906_0010
Revises: 20260906_0009
Create Date: 2026-09-06
"""

from __future__ import annotations

from typing import Sequence

from alembic import op

revision: str = "20260906_0010"
down_revision: str | None = "20260906_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 公开地图标注（约 GCJ-02）：保定理工学院 / 东院（莲池南大街 1956 号）
_SITE_ID = "00000000-0000-4000-8000-000000000001"
_NAME = "保定理工学院东院"
_LAT = 38.818143
_LNG = 115.484621
_RADIUS_M = 800


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE attendance_sites
        SET name = '{_NAME}',
            lat = {_LAT},
            lng = {_LNG},
            radius_m = {_RADIUS_M},
            enabled = true
        WHERE id = '{_SITE_ID}'
        """
    )
    op.execute(
        f"""
        INSERT INTO attendance_sites (id, name, lat, lng, radius_m, enabled)
        SELECT '{_SITE_ID}', '{_NAME}', {_LAT}, {_LNG}, {_RADIUS_M}, true
        WHERE NOT EXISTS (
          SELECT 1 FROM attendance_sites WHERE id = '{_SITE_ID}'
        )
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE attendance_sites
        SET name = '默认总部',
            lat = 39.9042,
            lng = 116.4074,
            radius_m = 100000,
            enabled = true
        WHERE id = '{_SITE_ID}'
        """
    )
