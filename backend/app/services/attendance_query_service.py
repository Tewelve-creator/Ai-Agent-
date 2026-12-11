"""Attendance Query Service：兼容门面，委托 Today/Daily/Monthly/Statistics。

禁止调用 Calculator、禁止写库。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attendance import AttendanceShift
from app.services.attendance_queries import (
    AttendanceDailyQuery,
    AttendanceMonthlyQuery,
    AttendanceStatisticsQuery,
    AttendanceTodayQuery,
)
from app.services.attendance_rules import shift_to_dict
from app.services.attendance_scope import AttendanceScope, scope_is_cross_owner


class AttendanceQueryService:
    def __init__(self, db: AsyncSession, owner_id: str):
        self.db = db
        self.owner_id = owner_id
        self._today = AttendanceTodayQuery(db, owner_id)
        self._daily = AttendanceDailyQuery(db, owner_id)
        self._monthly = AttendanceMonthlyQuery(db, owner_id)
        self._stats = AttendanceStatisticsQuery(db, owner_id)

    async def settings(self) -> dict:
        return await self._today.settings()

    async def list_shifts(self) -> list[dict]:
        result = await self.db.execute(
            select(AttendanceShift)
            .where(AttendanceShift.enabled.is_(True))
            .order_by(AttendanceShift.code.asc())
        )
        return [shift_to_dict(s) for s in result.scalars().all() if s]

    async def today(self) -> dict:
        return await self._today.today()

    async def get_daily(
        self,
        *,
        day: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        scope_all: bool = False,
        scope: AttendanceScope | None = None,
        owner_ids: list[str] | None = None,
        limit: int = 100,
    ) -> list[dict]:
        resolved = scope or (AttendanceScope.TEAM if scope_all else AttendanceScope.SELF)
        return await self._daily.get_daily(
            day=day,
            date_from=date_from,
            date_to=date_to,
            scope=resolved,
            owner_ids=owner_ids,
            limit=limit,
        )

    async def get_summary(self, *, month: str | None = None) -> dict:
        return await self._monthly.get_summary(month=month)

    async def records(
        self,
        *,
        today_only: bool = False,
        scope_all: bool = False,
        scope: AttendanceScope | None = None,
        owner_ids: list[str] | None = None,
        limit: int = 50,
    ) -> list[dict]:
        resolved = scope or (AttendanceScope.TEAM if scope_all else AttendanceScope.SELF)
        return await self._stats.records(
            today_only=today_only, scope=resolved, owner_ids=owner_ids, limit=limit
        )

    async def events(
        self,
        *,
        scope_all: bool = False,
        scope: AttendanceScope | None = None,
        owner_ids: list[str] | None = None,
        limit: int = 50,
    ) -> list[dict]:
        resolved = scope or (AttendanceScope.TEAM if scope_all else AttendanceScope.SELF)
        return await self._stats.events(scope=resolved, owner_ids=owner_ids, limit=limit)

    async def audit(
        self,
        *,
        scope_all: bool = False,
        scope: AttendanceScope | None = None,
        owner_ids: list[str] | None = None,
        limit: int = 50,
    ) -> list[dict]:
        resolved = scope or (AttendanceScope.TEAM if scope_all else AttendanceScope.SELF)
        return await self._stats.audit(scope=resolved, owner_ids=owner_ids, limit=limit)

    async def team_day_stats(
        self, *, day: str | None = None, owner_ids: list[str] | None = None, limit: int = 200
    ) -> dict:
        return await self._stats.team_day_stats(day=day, owner_ids=owner_ids, limit=limit)

    async def team_today_roster(
        self,
        *,
        day: str | None = None,
        owner_ids: list[str],
        phone_tails: dict[str, str] | None = None,
        department: dict | None = None,
        hint: str | None = None,
    ) -> dict:
        return await self._stats.team_today_roster(
            day=day,
            owner_ids=owner_ids,
            phone_tails=phone_tails,
            department=department,
            hint=hint,
        )
