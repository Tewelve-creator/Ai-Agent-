"""AttendanceReportService：日/周/月/部门报表（确定性聚合）。"""

from __future__ import annotations

from calendar import monthrange
from datetime import datetime, timezone

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attendance import AttendanceDaily
from app.services.attendance_queries import AttendanceDailyQuery, AttendanceStatisticsQuery
from app.services.attendance_rules import parse_year_month, punch_day_for
from app.services.attendance_scope import AttendanceScope, scope_is_cross_owner


def _csv_cell(value: object) -> str:
    """防 CSV 公式注入：对 =+-@ 开头加前缀单引号。"""
    text = str(value if value is not None else "")
    if text and text[0] in {"=", "+", "-", "@", "\t", "\r"}:
        text = "'" + text
    return text.replace(",", " ")


class AttendanceReportService:
    def __init__(self, db: AsyncSession, owner_id: str):
        self.db = db
        self.owner_id = owner_id
        self._daily = AttendanceDailyQuery(db, owner_id)
        self._stats = AttendanceStatisticsQuery(db, owner_id)

    async def monthly_report(
        self,
        *,
        month: str | None = None,
        scope: AttendanceScope = AttendanceScope.SELF,
        owner_ids: list[str] | None = None,
        include_rows: bool = True,
        row_limit: int = 5000,
    ) -> dict:
        org = await self._daily.settings()
        tz = org.get("timezone") or "Asia/Shanghai"
        today = punch_day_for(datetime.now(timezone.utc), tz)
        ym = parse_year_month(month) or today[:7]
        year, mon = int(ym[:4]), int(ym[5:7])
        last = monthrange(year, mon)[1]
        date_from = f"{ym}-01"
        date_to = f"{ym}-{last:02d}"

        # 聚合用 SQL，避免 limit 截断导致比率失真
        stmt = select(
            func.count().label("total_rows"),
            func.coalesce(func.sum(case((AttendanceDaily.status == "complete", 1), else_=0)), 0).label(
                "complete_days"
            ),
            func.coalesce(func.sum(case((AttendanceDaily.is_late.is_(True), 1), else_=0)), 0).label(
                "late_days"
            ),
            func.coalesce(
                func.sum(case((AttendanceDaily.is_early_leave.is_(True), 1), else_=0)), 0
            ).label("early_leave_days"),
            func.coalesce(func.sum(case((AttendanceDaily.status == "absent", 1), else_=0)), 0).label(
                "absent_days"
            ),
            func.coalesce(func.sum(AttendanceDaily.work_minutes), 0).label("work_minutes"),
        ).where(
            AttendanceDaily.work_day >= date_from,
            AttendanceDaily.work_day <= date_to,
        )
        if not scope_is_cross_owner(scope):
            stmt = stmt.where(AttendanceDaily.owner_id == self.owner_id)
        elif owner_ids is not None:
            if not owner_ids:
                return {
                    "kind": "monthly",
                    "year_month": ym,
                    "from": date_from,
                    "to": date_to,
                    "scope": scope.value,
                    "total_rows": 0,
                    "complete_days": 0,
                    "late_days": 0,
                    "early_leave_days": 0,
                    "absent_days": 0,
                    "work_minutes": 0,
                    "late_rate": 0.0,
                    "complete_rate": 0.0,
                    "rows": [],
                    "rows_truncated": False,
                }
            stmt = stmt.where(AttendanceDaily.owner_id.in_(owner_ids))
        agg = (await self.db.execute(stmt)).one()
        total = int(agg.total_rows or 0)
        late_days = int(agg.late_days or 0)
        complete = int(agg.complete_days or 0)
        early_days = int(agg.early_leave_days or 0)
        absent = int(agg.absent_days or 0)
        work_minutes = int(agg.work_minutes or 0)

        rows: list[dict] = []
        if include_rows:
            rows = await self._daily.get_daily(
                date_from=date_from,
                date_to=date_to,
                scope=scope,
                owner_ids=owner_ids,
                limit=max(1, min(int(row_limit or 5000), 20000)),
            )

        return {
            "kind": "monthly",
            "year_month": ym,
            "from": date_from,
            "to": date_to,
            "scope": scope.value,
            "total_rows": total,
            "complete_days": complete,
            "late_days": late_days,
            "early_leave_days": early_days,
            "absent_days": absent,
            "work_minutes": work_minutes,
            "late_rate": round(late_days / total, 4) if total else 0.0,
            "complete_rate": round(complete / total, 4) if total else 0.0,
            "rows": rows,
            "rows_truncated": bool(include_rows and total > len(rows)),
        }

    async def team_day_report(self, *, day: str | None = None) -> dict:
        stats = await self._stats.team_day_stats(day=day)
        return {"kind": "team_day", **stats}

    async def export_monthly_csv(
        self, *, month: str | None = None, scope: AttendanceScope = AttendanceScope.SELF, owner_ids: list[str] | None = None
    ) -> bytes:
        report = await self.monthly_report(
            month=month, scope=scope, owner_ids=owner_ids, include_rows=True, row_limit=5000
        )
        lines = [
            "owner_id,work_day,status,check_in_at,check_out_at,late_minutes,early_leave_minutes,work_minutes"
        ]
        for r in report.get("rows") or []:
            lines.append(
                ",".join(
                    [
                        _csv_cell(r.get("owner_id") or ""),
                        _csv_cell(r.get("work_day") or ""),
                        _csv_cell(r.get("status") or ""),
                        _csv_cell(r.get("check_in_at") or ""),
                        _csv_cell(r.get("check_out_at") or ""),
                        _csv_cell(r.get("late_minutes") or 0),
                        _csv_cell(r.get("early_leave_minutes") or 0),
                        _csv_cell(r.get("work_minutes") if r.get("work_minutes") is not None else ""),
                    ]
                )
            )
        return ("\n".join(lines) + "\n").encode("utf-8-sig")

    async def export_monthly_xlsx(
        self, *, month: str | None = None, scope: AttendanceScope = AttendanceScope.SELF, owner_ids: list[str] | None = None
    ) -> bytes:
        try:
            import pandas as pd
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("pandas_required") from exc
        from io import BytesIO

        report = await self.monthly_report(
            month=month, scope=scope, owner_ids=owner_ids, include_rows=True, row_limit=5000
        )
        df = pd.DataFrame(report.get("rows") or [])
        buf = BytesIO()
        df.to_excel(buf, index=False)
        return buf.getvalue()
