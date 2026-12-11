"""AttendanceQuery 拆分层：Today / Daily / Monthly / Statistics。

AttendanceQueryService 继续作为兼容门面，委托到本模块。
"""

from __future__ import annotations

from calendar import monthrange
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attendance import (
    AttendanceAuditLog,
    AttendanceDaily,
    AttendanceEvent,
    AttendanceRecord,
    AttendanceSettings,
    AttendanceShift,
    AttendanceUserShiftDefault,
)
from app.services.attendance_rules import (
    SHIFT_STANDARD_ID,
    early_leave_minutes_for,
    late_minutes_for,
    merge_org_and_shift,
    parse_team_roster_day,
    parse_work_day,
    parse_year_month,
    punch_day_for,
    settings_to_dict,
    shift_to_dict,
    to_local,
)
from app.services.attendance_scope import AttendanceScope, scope_is_cross_owner


class _QueryBase:
    def __init__(self, db: AsyncSession, owner_id: str):
        self.db = db
        self.owner_id = owner_id

    async def settings(self) -> dict:
        result = await self.db.execute(
            select(AttendanceSettings)
            .where(AttendanceSettings.enabled.is_(True))
            .order_by(AttendanceSettings.created_at.asc())
            .limit(1)
        )
        return settings_to_dict(result.scalar_one_or_none())

    async def _shift_map(self, ids: set[str]) -> dict[str, AttendanceShift]:
        if not ids:
            return {}
        result = await self.db.execute(select(AttendanceShift).where(AttendanceShift.id.in_(list(ids))))
        return {s.id: s for s in result.scalars().all()}

    def _daily_to_dict(self, d: AttendanceDaily, shift: AttendanceShift | None = None) -> dict:
        sd = shift_to_dict(shift) if shift else None
        return {
            "id": d.id,
            "owner_id": d.owner_id,
            "work_day": d.work_day,
            "shift_id": d.shift_id,
            "shift_code": (sd or {}).get("code") if sd else None,
            "shift_name": (sd or {}).get("name") if sd else None,
            "work_start": (sd or {}).get("work_start") if sd else None,
            "work_end": (sd or {}).get("work_end") if sd else None,
            "check_in_at": d.check_in_at.isoformat() if d.check_in_at else None,
            "check_out_at": d.check_out_at.isoformat() if d.check_out_at else None,
            "work_minutes": d.work_minutes,
            "late_minutes": int(d.late_minutes or 0),
            "early_leave_minutes": int(d.early_leave_minutes or 0),
            "is_late": bool(d.is_late),
            "is_early_leave": bool(d.is_early_leave),
            "status": d.status,
            "calculated_at": d.calculated_at.isoformat() if d.calculated_at else None,
        }

    async def _resolve_shift_row(self, owner_id: str, work_day: str) -> AttendanceShift | None:
        result = await self.db.execute(
            select(AttendanceUserShiftDefault)
            .where(
                AttendanceUserShiftDefault.owner_id == owner_id,
                AttendanceUserShiftDefault.effective_from <= work_day,
            )
            .order_by(
                AttendanceUserShiftDefault.effective_from.desc(),
                AttendanceUserShiftDefault.created_at.desc(),
            )
            .limit(1)
        )
        default = result.scalar_one_or_none()
        if default:
            r = await self.db.execute(select(AttendanceShift).where(AttendanceShift.id == default.shift_id))
            shift = r.scalar_one_or_none()
            if shift and shift.enabled:
                return shift
        r = await self.db.execute(
            select(AttendanceShift).where(
                AttendanceShift.code == "standard",
                AttendanceShift.enabled.is_(True),
            )
        )
        shift = r.scalar_one_or_none()
        if shift:
            return shift
        r = await self.db.execute(select(AttendanceShift).where(AttendanceShift.id == SHIFT_STANDARD_ID))
        return r.scalar_one_or_none()


class AttendanceTodayQuery(_QueryBase):
    async def today(self) -> dict:
        return await self.for_owner_day(self.owner_id, day=None)

    async def for_owner_day(self, owner_id: str, *, day: str | None = None) -> dict:
        org = await self.settings()
        tz = org.get("timezone") or "Asia/Shanghai"
        work_day = parse_work_day(day) if day else punch_day_for(datetime.now(timezone.utc), tz)
        result = await self.db.execute(
            select(AttendanceDaily).where(
                AttendanceDaily.owner_id == owner_id,
                AttendanceDaily.work_day == work_day,
            )
        )
        daily = result.scalar_one_or_none()
        shift: AttendanceShift | None = None
        if daily:
            sm = await self._shift_map({daily.shift_id})
            shift = sm.get(daily.shift_id)
        else:
            shift = await self._resolve_shift_row(owner_id, work_day)

        shift_d = shift_to_dict(shift) or {}
        effective_rules = merge_org_and_shift(org, shift_d) if shift_d else dict(org)

        check_in_status = None
        check_out_status = None
        late_m = 0
        early_m = 0
        is_late = False
        is_early = False
        status = "absent"
        check_in = None
        check_out = None
        work_minutes = None
        check_in_source = None  # camera | makeup | None
        check_out_source = None

        # 当日流水（含补卡）用于来源标记
        rec = await self.db.execute(
            select(AttendanceRecord)
            .where(
                AttendanceRecord.owner_id == owner_id,
                AttendanceRecord.punch_day == work_day,
            )
            .order_by(AttendanceRecord.punched_at.asc())
        )
        day_rows = list(rec.scalars().all())
        cin_row = next((r for r in day_rows if r.punch_type == "in"), None)
        cout_row = next((r for r in day_rows if r.punch_type == "out"), None)
        if cin_row:
            check_in_source = "makeup" if (cin_row.client == "makeup" or cin_row.time_status == "makeup") else "camera"
        if cout_row:
            check_out_source = "makeup" if (cout_row.client == "makeup" or cout_row.time_status == "makeup") else "camera"

        if daily:
            check_in = daily.check_in_at.isoformat() if daily.check_in_at else None
            check_out = daily.check_out_at.isoformat() if daily.check_out_at else None
            late_m = int(daily.late_minutes or 0)
            early_m = int(daily.early_leave_minutes or 0)
            is_late = bool(daily.is_late)
            is_early = bool(daily.is_early_leave)
            status = daily.status
            work_minutes = daily.work_minutes
            if check_in_source == "makeup":
                check_in_status = "makeup"
            else:
                check_in_status = "late" if is_late else ("on_time" if check_in else None)
            if check_out_source == "makeup":
                check_out_status = "makeup"
            else:
                check_out_status = "early_leave" if is_early else ("on_time" if check_out else None)
        else:
            cin = cin_row
            cout = cout_row
            check_in = cin.punched_at.isoformat() if cin and cin.punched_at else None
            check_out = cout.punched_at.isoformat() if cout and cout.punched_at else None
            check_in_status = cin.time_status if cin else None
            check_out_status = cout.time_status if cout else None
            is_late = bool(cin.is_late) if cin else False
            is_early = bool(cout.is_early_leave) if cout else False
            if cin and cin.punched_at and shift_d and check_in_source != "makeup":
                late_m = late_minutes_for(to_local(cin.punched_at, tz), shift_d)
                is_late = late_m > 0
                check_in_status = "late" if is_late else "on_time"
            if cout and cout.punched_at and shift_d and check_out_source != "makeup":
                early_m = early_leave_minutes_for(to_local(cout.punched_at, tz), shift_d)
                is_early = early_m > 0
                check_out_status = "early_leave" if is_early else "on_time"
            if cin and cout and cin.punched_at and cout.punched_at:
                work_minutes = max(0, int((cout.punched_at - cin.punched_at).total_seconds() // 60))
            if cin and cout:
                status = "complete"
            elif cin or cout:
                status = "pending"
            else:
                status = "absent"

        return {
            "work_day": work_day,
            "owner_id": owner_id,
            "check_in": check_in,
            "check_out": check_out,
            "check_in_status": check_in_status,
            "check_out_status": check_out_status,
            "check_in_source": check_in_source,
            "check_out_source": check_out_source,
            "is_late": is_late,
            "is_early_leave": is_early,
            "late_minutes": late_m,
            "early_leave_minutes": early_m,
            "work_minutes": work_minutes,
            "status": status,
            "shift_id": shift.id if shift else None,
            "shift_code": shift.code if shift else None,
            "shift_name": shift.name if shift else None,
            "rules": effective_rules,
            "demo": False,
        }


class AttendanceDailyQuery(_QueryBase):
    async def get_daily(
        self,
        *,
        day: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        scope: AttendanceScope = AttendanceScope.SELF,
        owner_ids: list[str] | None = None,
        limit: int = 100,
    ) -> list[dict]:
        cross = scope_is_cross_owner(scope)
        if day:
            day = parse_work_day(day)
        if date_from:
            date_from = parse_work_day(date_from)
        if date_to:
            date_to = parse_work_day(date_to)
        if date_from and date_to and date_from > date_to:
            raise ValueError("invalid_date_range")

        if cross and not day and not date_from and not date_to:
            org = await self.settings()
            day = punch_day_for(datetime.now(timezone.utc), org.get("timezone") or "Asia/Shanghai")

        if not cross and not day and not date_from and not date_to:
            org = await self.settings()
            today = punch_day_for(datetime.now(timezone.utc), org.get("timezone") or "Asia/Shanghai")
            date_from = f"{today[:7]}-01"
            date_to = today

        stmt = select(AttendanceDaily).order_by(AttendanceDaily.work_day.desc()).limit(limit)
        if not cross:
            stmt = stmt.where(AttendanceDaily.owner_id == self.owner_id)
        elif owner_ids is not None:
            if not owner_ids:
                return []
            stmt = stmt.where(AttendanceDaily.owner_id.in_(owner_ids))
        if day:
            stmt = stmt.where(AttendanceDaily.work_day == day)
        else:
            if date_from:
                stmt = stmt.where(AttendanceDaily.work_day >= date_from)
            if date_to:
                stmt = stmt.where(AttendanceDaily.work_day <= date_to)
        result = await self.db.execute(stmt)
        rows = list(result.scalars().all())
        sm = await self._shift_map({r.shift_id for r in rows})
        return [self._daily_to_dict(r, sm.get(r.shift_id)) for r in rows]


class AttendanceMonthlyQuery(_QueryBase):
    def __init__(self, db: AsyncSession, owner_id: str):
        super().__init__(db, owner_id)
        self._daily = AttendanceDailyQuery(db, owner_id)
        self._today = AttendanceTodayQuery(db, owner_id)

    async def get_summary(self, *, month: str | None = None) -> dict:
        org = await self.settings()
        tz = org.get("timezone") or "Asia/Shanghai"
        now_local_day = punch_day_for(datetime.now(timezone.utc), tz)
        ym = parse_year_month(month) or now_local_day[:7]
        year, mon = int(ym[:4]), int(ym[5:7])
        last = monthrange(year, mon)[1]
        date_from = f"{ym}-01"
        date_to = f"{ym}-{last:02d}"

        today_list = await self._daily.get_daily(day=now_local_day, scope=AttendanceScope.SELF, limit=1)
        today = today_list[0] if today_list else {
            "owner_id": self.owner_id,
            "work_day": now_local_day,
            "shift_id": None,
            "shift_code": None,
            "shift_name": None,
            "check_in_at": None,
            "check_out_at": None,
            "work_minutes": None,
            "late_minutes": 0,
            "early_leave_minutes": 0,
            "is_late": False,
            "is_early_leave": False,
            "status": "absent",
            "calculated_at": None,
        }
        if not today_list:
            t = await self._today.today()
            today = {
                "owner_id": self.owner_id,
                "work_day": t["work_day"],
                "shift_id": t.get("shift_id"),
                "shift_code": t.get("shift_code"),
                "shift_name": t.get("shift_name"),
                "check_in_at": t.get("check_in"),
                "check_out_at": t.get("check_out"),
                "work_minutes": t.get("work_minutes"),
                "late_minutes": t.get("late_minutes") or 0,
                "early_leave_minutes": t.get("early_leave_minutes") or 0,
                "is_late": t.get("is_late") or False,
                "is_early_leave": t.get("is_early_leave") or False,
                "status": t.get("status") or "absent",
                "calculated_at": None,
            }

        month_rows = await self._daily.get_daily(
            date_from=date_from, date_to=date_to, scope=AttendanceScope.SELF, limit=200
        )
        late_days = sum(1 for r in month_rows if r.get("is_late"))
        early_days = sum(1 for r in month_rows if r.get("is_early_leave"))
        complete_days = sum(1 for r in month_rows if r.get("status") == "complete")
        work_minutes = sum(int(r["work_minutes"] or 0) for r in month_rows)
        late_minutes = sum(int(r["late_minutes"] or 0) for r in month_rows)
        early_minutes = sum(int(r["early_leave_minutes"] or 0) for r in month_rows)

        return {
            "today": today,
            "month": {
                "year_month": ym,
                "from": date_from,
                "to": date_to,
                "days_recorded": len(month_rows),
                "complete_days": complete_days,
                "late_days": late_days,
                "early_leave_days": early_days,
                "work_minutes": work_minutes,
                "late_minutes": late_minutes,
                "early_leave_minutes": early_minutes,
            },
        }


class AttendanceStatisticsQuery(_QueryBase):
    def __init__(self, db: AsyncSession, owner_id: str):
        super().__init__(db, owner_id)
        self._daily = AttendanceDailyQuery(db, owner_id)
        self._today = AttendanceTodayQuery(db, owner_id)

    async def team_day_stats(
        self, *, day: str | None = None, owner_ids: list[str] | None = None, limit: int = 200
    ) -> dict:
        org = await self.settings()
        tz = org.get("timezone") or "Asia/Shanghai"
        work_day = parse_work_day(day) if day else punch_day_for(datetime.now(timezone.utc), tz)
        rows = await self._daily.get_daily(
            day=work_day, scope=AttendanceScope.TEAM, owner_ids=owner_ids, limit=limit
        )
        late = [r for r in rows if r.get("is_late")]
        early = [r for r in rows if r.get("is_early_leave")]
        absent = [r for r in rows if r.get("status") == "absent"]
        complete = [r for r in rows if r.get("status") == "complete"]
        return {
            "work_day": work_day,
            "total": len(rows),
            "late_count": len(late),
            "early_leave_count": len(early),
            "absent_count": len(absent),
            "complete_count": len(complete),
            "late_owners": [r["owner_id"] for r in late],
            "absent_owners": [r["owner_id"] for r in absent],
            "rows": rows,
        }

    async def team_today_roster(
        self,
        *,
        day: str | None = None,
        owner_ids: list[str],
        phone_tails: dict[str, str] | None = None,
        department: dict | None = None,
        hint: str | None = None,
    ) -> dict:
        org = await self.settings()
        tz = org.get("timezone") or "Asia/Shanghai"
        work_day = parse_team_roster_day(day, timezone_name=tz)
        tails = phone_tails or {}

        if not owner_ids:
            return {
                "work_day": work_day,
                "department": department,
                "hint": hint,
                "total": 0,
                "late_count": 0,
                "early_leave_count": 0,
                "absent_count": 0,
                "complete_count": 0,
                "pending_count": 0,
                "items": [],
            }

        daily_rows = (
            await self.db.execute(
                select(AttendanceDaily).where(
                    AttendanceDaily.owner_id.in_(owner_ids),
                    AttendanceDaily.work_day == work_day,
                )
            )
        ).scalars().all()
        daily_by_owner = {d.owner_id: d for d in daily_rows}

        rec_rows = (
            await self.db.execute(
                select(AttendanceRecord)
                .where(
                    AttendanceRecord.owner_id.in_(owner_ids),
                    AttendanceRecord.punch_day == work_day,
                )
                .order_by(AttendanceRecord.punched_at.asc())
            )
        ).scalars().all()
        records_by_owner: dict[str, list] = {oid: [] for oid in owner_ids}
        for r in rec_rows:
            records_by_owner.setdefault(r.owner_id, []).append(r)

        shift_ids = {d.shift_id for d in daily_rows if d.shift_id}
        sm = await self._shift_map(shift_ids)

        # 无 Daily 的成员：批量解析默认班次（按 owner 可能不同，逐个兜底）
        default_shift_cache: dict[str, AttendanceShift | None] = {}

        items: list[dict] = []
        for oid in owner_ids:
            daily = daily_by_owner.get(oid)
            day_rows = records_by_owner.get(oid) or []
            if daily:
                shift = sm.get(daily.shift_id)
            else:
                if oid not in default_shift_cache:
                    default_shift_cache[oid] = await self._resolve_shift_row(oid, work_day)
                shift = default_shift_cache[oid]

            shift_d = shift_to_dict(shift) or {}
            check_in_status = None
            check_out_status = None
            late_m = 0
            early_m = 0
            is_late = False
            is_early = False
            status = "absent"
            check_in = None
            check_out = None
            work_minutes = None
            check_in_source = None
            check_out_source = None

            cin_row = next((r for r in day_rows if r.punch_type == "in"), None)
            cout_row = next((r for r in day_rows if r.punch_type == "out"), None)
            if cin_row:
                check_in_source = (
                    "makeup" if (cin_row.client == "makeup" or cin_row.time_status == "makeup") else "camera"
                )
            if cout_row:
                check_out_source = (
                    "makeup" if (cout_row.client == "makeup" or cout_row.time_status == "makeup") else "camera"
                )

            if daily:
                check_in = daily.check_in_at.isoformat() if daily.check_in_at else None
                check_out = daily.check_out_at.isoformat() if daily.check_out_at else None
                late_m = int(daily.late_minutes or 0)
                early_m = int(daily.early_leave_minutes or 0)
                is_late = bool(daily.is_late)
                is_early = bool(daily.is_early_leave)
                status = daily.status
                work_minutes = daily.work_minutes
                if check_in_source == "makeup":
                    check_in_status = "makeup"
                else:
                    check_in_status = "late" if is_late else ("on_time" if check_in else None)
                if check_out_source == "makeup":
                    check_out_status = "makeup"
                else:
                    check_out_status = "early_leave" if is_early else ("on_time" if check_out else None)
            else:
                cin, cout = cin_row, cout_row
                check_in = cin.punched_at.isoformat() if cin and cin.punched_at else None
                check_out = cout.punched_at.isoformat() if cout and cout.punched_at else None
                check_in_status = cin.time_status if cin else None
                check_out_status = cout.time_status if cout else None
                is_late = bool(cin.is_late) if cin else False
                is_early = bool(cout.is_early_leave) if cout else False
                if cin and cin.punched_at and shift_d and check_in_source != "makeup":
                    late_m = late_minutes_for(to_local(cin.punched_at, tz), shift_d)
                    is_late = late_m > 0
                    check_in_status = "late" if is_late else "on_time"
                if cout and cout.punched_at and shift_d and check_out_source != "makeup":
                    early_m = early_leave_minutes_for(to_local(cout.punched_at, tz), shift_d)
                    is_early = early_m > 0
                    check_out_status = "early_leave" if is_early else "on_time"
                if cin and cout and cin.punched_at and cout.punched_at:
                    work_minutes = max(0, int((cout.punched_at - cin.punched_at).total_seconds() // 60))
                if cin and cout:
                    status = "complete"
                elif cin or cout:
                    status = "pending"
                else:
                    status = "absent"

            items.append(
                {
                    "owner_id": oid,
                    "phone_tail": tails.get(oid) or "",
                    "check_in": check_in,
                    "check_out": check_out,
                    "check_in_status": check_in_status,
                    "check_out_status": check_out_status,
                    "check_in_source": check_in_source,
                    "check_out_source": check_out_source,
                    "is_late": is_late,
                    "is_early_leave": is_early,
                    "late_minutes": late_m,
                    "early_leave_minutes": early_m,
                    "work_minutes": work_minutes,
                    "status": status or "absent",
                    "shift_name": shift.name if shift else None,
                }
            )

        late_count = sum(1 for i in items if i.get("is_late"))
        early_count = sum(1 for i in items if i.get("is_early_leave"))
        absent_count = sum(1 for i in items if i.get("status") == "absent")
        complete_count = sum(1 for i in items if i.get("status") == "complete")
        pending_count = sum(1 for i in items if i.get("status") == "pending")
        return {
            "work_day": work_day,
            "department": department,
            "hint": hint,
            "total": len(items),
            "late_count": late_count,
            "early_leave_count": early_count,
            "absent_count": absent_count,
            "complete_count": complete_count,
            "pending_count": pending_count,
            "items": items,
        }

    async def events(
        self,
        *,
        scope: AttendanceScope = AttendanceScope.SELF,
        owner_ids: list[str] | None = None,
        limit: int = 50,
    ) -> list[dict]:
        cross = scope_is_cross_owner(scope)
        stmt = select(AttendanceEvent).order_by(AttendanceEvent.created_at.desc()).limit(limit)
        if not cross:
            stmt = stmt.where(AttendanceEvent.owner_id == self.owner_id)
        elif owner_ids is not None:
            if not owner_ids:
                return []
            stmt = stmt.where(AttendanceEvent.owner_id.in_(owner_ids))
        result = await self.db.execute(stmt)
        rows = result.scalars().all()
        return [
            {
                "id": e.id,
                "owner_id": e.owner_id,
                "event_type": e.event_type,
                "punch_type": e.punch_type,
                "lat": None if cross else e.lat,
                "lng": None if cross else e.lng,
                "distance_m": e.distance_m if not cross else None,
                "face_score": None,
                "threshold": None,
                "detail": {} if cross else (e.detail or {}),
                "device_info": {} if cross else (e.device_info or {}),
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in rows
        ]

    async def audit(
        self,
        *,
        scope: AttendanceScope = AttendanceScope.SELF,
        owner_ids: list[str] | None = None,
        limit: int = 50,
    ) -> list[dict]:
        cross = scope_is_cross_owner(scope)
        stmt = select(AttendanceAuditLog).order_by(AttendanceAuditLog.created_at.desc()).limit(limit)
        if not cross:
            stmt = stmt.where(AttendanceAuditLog.owner_id == self.owner_id)
        elif owner_ids is not None:
            if not owner_ids:
                return []
            stmt = stmt.where(AttendanceAuditLog.owner_id.in_(owner_ids))
        result = await self.db.execute(stmt)
        rows = result.scalars().all()
        return [
            {
                "id": a.id,
                "owner_id": a.owner_id,
                "action": a.action,
                "outcome": a.outcome,
                "reason_code": a.reason_code,
                "reason_message": a.reason_message,
                "geo_distance_m": None if cross else a.geo_distance_m,
                "face_score": None if cross else a.face_score,
                "threshold": None if cross else a.threshold,
                "request_id": "" if cross else a.request_id,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in rows
        ]

    async def records(
        self,
        *,
        today_only: bool = False,
        scope: AttendanceScope = AttendanceScope.SELF,
        owner_ids: list[str] | None = None,
        limit: int = 50,
    ) -> list[dict]:
        stmt = select(AttendanceRecord).order_by(AttendanceRecord.punched_at.desc()).limit(limit)
        if not scope_is_cross_owner(scope):
            stmt = stmt.where(AttendanceRecord.owner_id == self.owner_id)
        elif owner_ids is not None:
            if not owner_ids:
                return []
            stmt = stmt.where(AttendanceRecord.owner_id.in_(owner_ids))
        if today_only:
            org = await self.settings()
            day = punch_day_for(datetime.now(timezone.utc), org.get("timezone") or "Asia/Shanghai")
            stmt = stmt.where(AttendanceRecord.punch_day == day)
        result = await self.db.execute(stmt)
        return [
            {
                "id": r.id,
                "owner_id": r.owner_id,
                "punch_type": r.punch_type,
                "punched_at": r.punched_at.isoformat() if r.punched_at else None,
                "lat": r.lat,
                "lng": r.lng,
                "distance_m": r.distance_m,
                "site_id": r.site_id,
                "face_score": None,
                "liveness_ok": r.liveness_ok,
                "is_late": bool(getattr(r, "is_late", False)),
                "is_early_leave": bool(getattr(r, "is_early_leave", False)),
                "time_status": getattr(r, "time_status", None) or "on_time",
                "shift_id": getattr(r, "shift_id", None),
                "client": r.client,
                "device_info": r.device_info or {},
            }
            for r in result.scalars().all()
        ]
