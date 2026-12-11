"""AttendanceAgentService：Agent 专用确定性组合分析（无 LLM）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.attendance_queries import AttendanceDailyQuery, AttendanceMonthlyQuery, AttendanceTodayQuery
from app.services.attendance_rules import punch_day_for
from app.services.attendance_scope import AttendanceScope


class AttendanceAgentService:
    def __init__(self, db: AsyncSession, owner_id: str):
        self.db = db
        self.owner_id = owner_id
        self._today = AttendanceTodayQuery(db, owner_id)
        self._daily = AttendanceDailyQuery(db, owner_id)
        self._monthly = AttendanceMonthlyQuery(db, owner_id)

    async def analyze_self(
        self,
        *,
        action: str = "summary",
        month: str | None = None,
        days: int = 30,
    ) -> tuple[dict, list[str], str]:
        """返回 (data, insights, summary)。"""
        act = (action or "summary").strip().lower()
        if act in {"today", "today_status"}:
            data = await self._today.today()
            insights: list[str] = []
            if data.get("is_late"):
                insights.append(f"今日上班迟到 {data.get('late_minutes') or 0} 分钟")
            if data.get("is_early_leave"):
                insights.append(f"今日下班早退 {data.get('early_leave_minutes') or 0} 分钟")
            if data.get("status") == "absent":
                insights.append("今日尚未产生有效打卡")
            summary = (
                f"今日（{data.get('work_day')}）状态：{data.get('status')}；"
                f"上班 {data.get('check_in') or '—'}，下班 {data.get('check_out') or '—'}"
            )
            return data, insights, summary

        if act in {"trend", "recent", "last30", "analyze"}:
            org = await self._today.settings()
            tz = org.get("timezone") or "Asia/Shanghai"
            end = punch_day_for(datetime.now(timezone.utc), tz)
            start_dt = datetime.strptime(end, "%Y-%m-%d").date() - timedelta(days=max(1, min(days, 90)) - 1)
            start = start_dt.isoformat()
            rows = await self._daily.get_daily(
                date_from=start, date_to=end, scope=AttendanceScope.SELF, limit=120
            )
            late_days = sum(1 for r in rows if r.get("is_late"))
            early_days = sum(1 for r in rows if r.get("is_early_leave"))
            complete = sum(1 for r in rows if r.get("status") == "complete")
            consecutive = self._max_consecutive_late(rows)
            data = {
                "from": start,
                "to": end,
                "days": len(rows),
                "late_days": late_days,
                "early_leave_days": early_days,
                "complete_days": complete,
                "max_consecutive_late": consecutive,
                "rows": rows,
            }
            insights = [
                f"近 {days} 天有记录 {len(rows)} 天，完整打卡 {complete} 天",
                f"迟到 {late_days} 天，早退 {early_days} 天",
            ]
            if consecutive >= 2:
                insights.append(f"出现连续迟到最长 {consecutive} 天，建议调整通勤安排")
            summary = f"{start}～{end}：迟到 {late_days} 天，完整 {complete} 天"
            return data, insights, summary

        # default: month summary
        summary_data = await self._monthly.get_summary(month=month)
        month = summary_data.get("month") or {}
        insights = [
            f"本月迟到 {month.get('late_days') or 0} 天（合计 {month.get('late_minutes') or 0} 分钟）",
            f"本月早退 {month.get('early_leave_days') or 0} 天",
            f"完整打卡 {month.get('complete_days') or 0} 天，工时 {month.get('work_minutes') or 0} 分钟",
        ]
        if (month.get("late_days") or 0) >= 3:
            insights.append("本月迟到偏多，建议预留通勤缓冲")
        summary = (
            f"{month.get('year_month')}：迟到 {month.get('late_days') or 0} 天，"
            f"完整 {month.get('complete_days') or 0} 天"
        )
        return summary_data, insights, summary

    @staticmethod
    def _max_consecutive_late(rows: list[dict]) -> int:
        ordered = sorted(rows, key=lambda r: r.get("work_day") or "")
        best = cur = 0
        for r in ordered:
            if r.get("is_late"):
                cur += 1
                best = max(best, cur)
            else:
                cur = 0
        return best
