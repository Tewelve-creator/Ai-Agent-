"""Attendance admin：Settings / Shifts / Sites 配置写路径（需 attendance:admin）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attendance import AttendanceSettings, AttendanceShift, AttendanceSite
from app.services.attendance_rules import normalize_timezone, settings_to_dict, shift_to_dict


def _site_to_dict(row: AttendanceSite) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "lat": float(row.lat),
        "lng": float(row.lng),
        "radius_m": float(row.radius_m),
        "enabled": bool(row.enabled),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


class AttendanceAdminService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_settings_row(self) -> AttendanceSettings | None:
        result = await self.db.execute(
            select(AttendanceSettings).order_by(AttendanceSettings.created_at.asc()).limit(1)
        )
        return result.scalar_one_or_none()

    async def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        row = await self.get_settings_row()
        if row is None:
            row = AttendanceSettings()
            self.db.add(row)
            await self.db.flush()

        allowed = {
            "name",
            "timezone",
            "workdays",
            "work_start",
            "work_end",
            "late_grace_minutes",
            "early_leave_grace_minutes",
            "punch_in_window_start",
            "punch_in_window_end",
            "punch_out_window_start",
            "punch_out_window_end",
            "max_punch_in_per_day",
            "max_punch_out_per_day",
            "enabled",
        }
        for key, val in patch.items():
            if key in allowed and val is not None:
                if key == "timezone":
                    val = normalize_timezone(str(val))
                setattr(row, key, val)
        await self.db.commit()
        await self.db.refresh(row)
        return settings_to_dict(row)

    async def list_shifts(self, *, include_disabled: bool = True) -> list[dict[str, Any]]:
        q = select(AttendanceShift).order_by(AttendanceShift.code.asc())
        if not include_disabled:
            q = q.where(AttendanceShift.enabled.is_(True))
        result = await self.db.execute(q)
        return [shift_to_dict(s) for s in result.scalars().all() if s]

    async def update_shift(self, shift_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        result = await self.db.execute(select(AttendanceShift).where(AttendanceShift.id == shift_id))
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError("not_found")
        allowed = {
            "name",
            "work_start",
            "work_end",
            "late_grace_minutes",
            "early_leave_grace_minutes",
            "punch_in_window_start",
            "punch_in_window_end",
            "punch_out_window_start",
            "punch_out_window_end",
            "enabled",
        }
        for key, val in patch.items():
            if key in allowed and val is not None:
                setattr(row, key, val)
        await self.db.commit()
        await self.db.refresh(row)
        out = shift_to_dict(row)
        if not out:
            raise ValueError("not_found")
        return out

    async def list_sites(self, *, include_disabled: bool = True) -> list[dict[str, Any]]:
        q = select(AttendanceSite).order_by(AttendanceSite.created_at.asc())
        if not include_disabled:
            q = q.where(AttendanceSite.enabled.is_(True))
        result = await self.db.execute(q)
        return [_site_to_dict(s) for s in result.scalars().all()]

    async def create_site(self, body: dict[str, Any]) -> dict[str, Any]:
        row = AttendanceSite(
            name=str(body.get("name") or "办公地点"),
            lat=float(body["lat"]),
            lng=float(body["lng"]),
            radius_m=float(body.get("radius_m") or 500),
            enabled=bool(body.get("enabled", True)),
        )
        self.db.add(row)
        await self.db.commit()
        await self.db.refresh(row)
        return _site_to_dict(row)

    async def update_site(self, site_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        result = await self.db.execute(select(AttendanceSite).where(AttendanceSite.id == site_id))
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError("not_found")
        for key in ("name", "lat", "lng", "radius_m", "enabled"):
            if key in patch and patch[key] is not None:
                setattr(row, key, patch[key])
        await self.db.commit()
        await self.db.refresh(row)
        return _site_to_dict(row)
