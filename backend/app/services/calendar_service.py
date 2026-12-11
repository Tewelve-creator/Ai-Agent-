"""日程管理 Service"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.calendar import CalendarEvent
from app.schemas.calendar import (
    CalendarEventCreate,
    CalendarEventOut,
    CalendarEventUpdate,
    CalendarListData,
)
from app.services.calendar_seed import SEED_EVENTS  # noqa: F401 — 保留导入兼容


def _norm_account(email: str | None) -> str:
    return (email or "").strip().lower()


class CalendarService:
    def __init__(self, db: AsyncSession, owner_id: str = ""):
        self.db = db
        self.owner_id = (owner_id or "").strip()

    def _owner_clause(self):
        return CalendarEvent.owner_id == self.owner_id if self.owner_id else CalendarEvent.id < 0

    async def ensure_seed(self) -> None:
        """不再注入共享演示日程；各账号日程互不影响，新账号为空。"""
        return

    async def list_events(
        self,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        event_types: list[str] | None = None,
        keyword: str | None = None,
        account_email: str | None = None,
    ) -> CalendarListData:
        await self.ensure_seed()
        stmt = select(CalendarEvent).where(self._owner_clause())
        if start:
            stmt = stmt.where(CalendarEvent.end_at >= start)
        if end:
            stmt = stmt.where(CalendarEvent.start_at <= end)
        if event_types:
            stmt = stmt.where(CalendarEvent.event_type.in_(event_types))
        if keyword:
            like = f"%{keyword.strip()}%"
            stmt = stmt.where(
                or_(CalendarEvent.title.ilike(like), CalendarEvent.location.ilike(like))
            )

        rows = (await self.db.scalars(stmt.order_by(CalendarEvent.start_at.asc()))).all()
        items = [CalendarEventOut.model_validate(r) for r in rows]

        def _aware(dt: datetime) -> datetime:
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)

        # 今日：优先用筛选范围内的“今天”，否则用种子数据基准日 2025-05-20
        today = _aware(start or datetime(2025, 5, 20, tzinfo=timezone.utc))
        day_start = today.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        today_items = [
            i for i in items if _aware(i.start_at) < day_end and _aware(i.end_at) >= day_start
        ]
        now = datetime.now(timezone.utc)
        upcoming = [i for i in items if _aware(i.start_at) >= now][:3]

        def _priority(event_type: str) -> str:
            if event_type == "important":
                return "高"
            if event_type in ("team", "room"):
                return "中"
            return "低"

        def _due_label(start: datetime) -> str:
            local = _aware(start).astimezone()
            today_local = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
            day_diff = (local.replace(hour=0, minute=0, second=0, microsecond=0) - today_local).days
            hm = local.strftime("%H:%M")
            if day_diff == 0:
                return f"今天 {hm}"
            if day_diff == 1:
                return f"明天 {hm}"
            if 0 < day_diff < 7:
                weekdays = "一二三四五六日"
                return f"周{weekdays[local.weekday()]} {hm}"
            return local.strftime("%m-%d %H:%M")

        # 待办：即将到来的日程（由真实事件派生，不再硬编码）
        todo_src = upcoming or [
            i for i in items if _aware(i.start_at) >= day_start
        ][:5]
        todos = [
            {
                "id": e.id,
                "title": e.title,
                "due": _due_label(e.start_at),
                "priority": _priority(e.event_type),
            }
            for e in todo_src[:5]
        ]

        # 提醒：未来 24h 内开始的日程 + 明日首场
        tomorrow = now + timedelta(days=1)
        reminders: list[dict] = []
        for e in items:
            start = _aware(e.start_at)
            if now <= start <= now + timedelta(hours=24):
                delta_min = int((start - now).total_seconds() // 60)
                if delta_min <= 60:
                    label = f"{delta_min} 分钟后：{e.title}" if delta_min > 0 else f"即将开始：{e.title}"
                else:
                    label = f"今日 {start.astimezone().strftime('%H:%M')}：{e.title}"
                reminders.append(
                    {
                        "id": e.id,
                        "title": label,
                        "time": start.astimezone().strftime("%H:%M"),
                    }
                )
        if len(reminders) < 2:
            for e in items:
                start = _aware(e.start_at)
                if tomorrow.date() == start.astimezone().date() and e.id not in {
                    r["id"] for r in reminders
                }:
                    reminders.append(
                        {
                            "id": e.id,
                            "title": f"明日 {start.astimezone().strftime('%H:%M')} {e.title}",
                            "time": "明天",
                        }
                    )
                if len(reminders) >= 3:
                    break

        return CalendarListData(
            items=items,
            total=len(items),
            today_items=today_items,
            upcoming_items=upcoming or today_items[:1],
            todos=todos,
            reminders=reminders[:5],
        )

    @staticmethod
    def _aware(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    @staticmethod
    def _split_participants(raw: str) -> list[str]:
        if not raw or not raw.strip():
            return []
        parts: list[str] = []
        for chunk in raw.replace("，", ",").replace("、", ",").replace(";", ",").replace("；", ",").split(","):
            name = chunk.strip()
            if name:
                parts.append(name)
        return parts

    @classmethod
    def _meeting_status(cls, start_at: datetime, end_at: datetime, now: datetime | None = None) -> str:
        now = now or datetime.now(timezone.utc)
        start = cls._aware(start_at)
        end = cls._aware(end_at)
        if end < now:
            return "completed"
        if start <= now <= end:
            return "ongoing"
        return "upcoming"

    @classmethod
    def _meeting_content(cls, row: CalendarEvent) -> str:
        """组装可供 Assistant 总结的会议文本（含纪要/描述）。"""
        start = cls._aware(row.start_at).astimezone()
        end = cls._aware(row.end_at).astimezone()
        people = cls._split_participants(row.participants)
        notes = (row.description or "").strip()
        if not notes:
            notes = "（暂无详细会议纪要，可根据标题、参会人与时间做要点回顾。）"
        lines = [
            f"会议标题：{row.title}",
            f"时间：{start.strftime('%Y-%m-%d %H:%M')} - {end.strftime('%H:%M')}",
            f"地点：{row.location or '待定'}",
            f"参会人：{'、'.join(people) if people else '未填写'}",
            "",
            "会议记录：",
            notes,
        ]
        return "\n".join(lines)

    async def list_meetings(
        self,
        *,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        status: str | None = None,
        account_email: str | None = None,
    ) -> list:
        """跨模块会议列表：返回梁孟帅约定的 MeetingOut 结构。"""
        from app.schemas.calendar import MeetingOut

        await self.ensure_seed()
        now = datetime.now(timezone.utc)

        start_bound = start_date
        end_bound = end_date
        if start_bound is not None:
            start_bound = self._aware(start_bound)
            # 仅日期（00:00）时从当天 0 点起
            if (
                start_bound.hour == 0
                and start_bound.minute == 0
                and start_bound.second == 0
                and start_bound.microsecond == 0
            ):
                pass
        if end_bound is not None:
            end_bound = self._aware(end_bound)
            # 仅日期（00:00）时扩到当天结束，便于 end_date=今天
            if (
                end_bound.hour == 0
                and end_bound.minute == 0
                and end_bound.second == 0
                and end_bound.microsecond == 0
            ):
                end_bound = end_bound + timedelta(days=1) - timedelta(microseconds=1)

        stmt = select(CalendarEvent).where(self._owner_clause())
        if start_bound is not None:
            stmt = stmt.where(CalendarEvent.end_at >= start_bound)
        if end_bound is not None:
            stmt = stmt.where(CalendarEvent.start_at <= end_bound)

        rows = (await self.db.scalars(stmt.order_by(CalendarEvent.start_at.asc()))).all()
        meetings: list[MeetingOut] = []
        for row in rows:
            st = self._meeting_status(row.start_at, row.end_at, now)
            if status and st != status:
                continue
            meetings.append(
                MeetingOut(
                    id=f"meeting-{row.id}",
                    title=row.title,
                    start_time=self._aware(row.start_at),
                    end_time=self._aware(row.end_at),
                    participants=self._split_participants(row.participants),
                    content=self._meeting_content(row),
                    status=st,  # type: ignore[arg-type]
                    location=row.location or "",
                    event_type=row.event_type or "",
                )
            )
        return meetings

    async def get_event(self, event_id: int) -> CalendarEventOut | None:
        row = await self.db.scalar(
            select(CalendarEvent).where(CalendarEvent.id == event_id, self._owner_clause())
        )
        return CalendarEventOut.model_validate(row) if row else None

    async def create_event(self, payload: CalendarEventCreate) -> CalendarEventOut:
        now = datetime.now(timezone.utc)
        data = payload.model_dump()
        data["account_email"] = _norm_account(data.get("account_email"))
        row = CalendarEvent(owner_id=self.owner_id, **data, created_at=now, updated_at=now)
        self.db.add(row)
        await self.db.flush()

        # 一期：勾选「发送会议邀请」时写入「已发送」邮件，模拟发出邀请（不单独 commit）
        if payload.send_invite:
            from app.schemas.email import EmailCreate
            from app.services.email_service import EmailService

            start = row.start_at
            end = row.end_at
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            start_local = start.astimezone()
            end_local = end.astimezone()
            recipients = (row.participants or "").strip() or "team@aiagent.com"
            body = (
                f"您好，\n\n"
                f"邀请您参加会议：{row.title}\n\n"
                f"时间：{start_local.strftime('%Y-%m-%d %H:%M')} - {end_local.strftime('%H:%M')}\n"
                f"地点：{row.location or '待定'}\n"
                f"参会人：{recipients}\n\n"
                f"{row.description or '请准时参加。'}\n\n"
                f"— 由日程管理自动发送（会议邀请模拟）\n"
                f"日程 ID：{row.id}"
            )
            email_svc = EmailService(self.db, self.owner_id)
            entity = email_svc._create_entity(
                EmailCreate(
                    subject=f"[会议邀请] {row.title}",
                    sender="calendar@aiagent.com",
                    recipients=recipients,
                    body=body,
                    status="read",
                    folder="sent",
                    category="会议",
                    snippet=f"会议邀请：{start_local.strftime('%m-%d %H:%M')} {row.location or ''}".strip(),
                    received_at=datetime.now(timezone.utc),
                    source="system",
                    mailbox=row.account_email or "",
                )
            )
            self.db.add(entity)

        await self.db.commit()
        await self.db.refresh(row)
        return CalendarEventOut.model_validate(row)

    async def update_event(self, event_id: int, payload: CalendarEventUpdate) -> CalendarEventOut | None:
        row = await self.db.scalar(
            select(CalendarEvent).where(CalendarEvent.id == event_id, self._owner_clause())
        )
        if not row:
            return None
        for k, v in payload.model_dump(exclude_unset=True).items():
            setattr(row, k, v)
        row.updated_at = datetime.now(timezone.utc)
        await self.db.commit()
        await self.db.refresh(row)
        return CalendarEventOut.model_validate(row)

    async def delete_event(self, event_id: int) -> bool:
        row = await self.db.scalar(
            select(CalendarEvent).where(CalendarEvent.id == event_id, self._owner_clause())
        )
        if not row:
            return False
        await self.db.delete(row)
        await self.db.commit()
        return True

    async def check_conflicts(
        self,
        start_at: datetime,
        end_at: datetime,
        exclude_id: int | None = None,
        account_email: str | None = None,
    ):
        """一期规则检测：时间区间重叠即冲突（非 AI）。"""
        await self.ensure_seed()
        stmt = select(CalendarEvent).where(
            self._owner_clause(),
            and_(CalendarEvent.start_at < end_at, CalendarEvent.end_at > start_at),
        )
        rows = (await self.db.scalars(stmt)).all()
        conflicts = [CalendarEventOut.model_validate(r) for r in rows if exclude_id != r.id]
        return {
            "has_conflict": len(conflicts) > 0,
            "conflicts": conflicts,
            "message": "存在时间冲突" if conflicts else "未检测到冲突",
        }
