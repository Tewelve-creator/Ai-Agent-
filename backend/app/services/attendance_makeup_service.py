"""补卡 / 异常申诉：考勤域内本地审批（预留 workflow 钩子）。"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attendance import AttendanceAppeal, AttendanceMakeupRequest, AttendanceRecord, AttendanceSite
from app.services.attendance_calculator import AttendanceCalculator
from app.services.attendance_rules import parse_hhmm_safe, parse_work_day, punch_day_for, resolve_tz, to_local
from app.services.attendance_scope import AttendanceScope, scope_is_cross_owner

logger = logging.getLogger("app.attendance.makeup")

# 补卡申请日允许区间（相对组织时区「今天」）
MAKEUP_DAY_LOOKBACK = 90
MAKEUP_DAY_LOOKAHEAD = 0


class AttendanceMakeupService:
    """approval_backend=local 本期实现；workflow 仅预留字段。"""

    def __init__(self, db: AsyncSession, owner_id: str):
        self.db = db
        self.owner_id = owner_id

    def _to_dict(self, row: AttendanceMakeupRequest, *, extra: dict | None = None) -> dict:
        out = {
            "id": row.id,
            "owner_id": row.owner_id,
            "work_day": row.work_day,
            "punch_type": row.punch_type,
            "requested_at": row.requested_at.isoformat() if row.requested_at else None,
            "reason": row.reason,
            "status": row.status,
            "reviewer_id": row.reviewer_id or None,
            "review_comment": row.review_comment or "",
            "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
            "approval_backend": row.approval_backend,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        if extra:
            out.update(extra)
        return out

    async def _org_tz_and_today(self) -> tuple[str, str]:
        calc = AttendanceCalculator(self.db)
        org = await calc.get_org_settings()
        tz = org.get("timezone") or "Asia/Shanghai"
        today = punch_day_for(datetime.now(timezone.utc), tz)
        return tz, today

    def _assert_work_day_window(self, day: str, today: str) -> None:
        d = date.fromisoformat(day)
        t = date.fromisoformat(today)
        if d < t - timedelta(days=MAKEUP_DAY_LOOKBACK):
            raise ValueError("date_out_of_range")
        if d > t + timedelta(days=MAKEUP_DAY_LOOKAHEAD):
            raise ValueError("date_out_of_range")

    async def _resolve_punch_at(
        self,
        *,
        work_day: str,
        punch_type: str,
        requested_at: datetime | None,
        punch_time: str | None,
        tz_name: str,
    ) -> datetime:
        """补卡时刻必须落在 work_day（组织时区），禁止用「提交墙钟」冒充历史打卡。"""
        calc = AttendanceCalculator(self.db)
        shift = await calc.resolve_shift(self.owner_id, work_day)
        default_hhmm = shift.work_start if punch_type == "in" else shift.work_end
        # 安全策略：忽略客户端自由 punch_time，一律班次正点，防美化历史出勤
        clock = parse_hhmm_safe(default_hhmm, default_hhmm)
        _ = punch_time
        _ = requested_at
        local = datetime.combine(date.fromisoformat(work_day), clock, tzinfo=resolve_tz(tz_name))
        return local.astimezone(timezone.utc)

    async def create(
        self,
        *,
        work_day: str,
        punch_type: str = "in",
        reason: str = "",
        requested_at: datetime | None = None,
        punch_time: str | None = None,
    ) -> dict:
        day = parse_work_day(work_day)
        pt = "out" if (punch_type or "").strip().lower() == "out" else "in"
        reason_s = (reason or "").strip()
        if len(reason_s) < 2:
            raise ValueError("reason_required")

        tz_name, today = await self._org_tz_and_today()
        self._assert_work_day_window(day, today)
        req_at = await self._resolve_punch_at(
            work_day=day,
            punch_type=pt,
            requested_at=requested_at,
            punch_time=punch_time,
            tz_name=tz_name,
        )

        pending = await self.db.execute(
            select(AttendanceMakeupRequest).where(
                AttendanceMakeupRequest.owner_id == self.owner_id,
                AttendanceMakeupRequest.work_day == day,
                AttendanceMakeupRequest.punch_type == pt,
                AttendanceMakeupRequest.status == "pending",
            )
        )
        if pending.scalar_one_or_none():
            raise ValueError("duplicate_pending")

        # 同日同类型已通过：视为已补齐，禁止再发
        approved = await self.db.execute(
            select(AttendanceMakeupRequest).where(
                AttendanceMakeupRequest.owner_id == self.owner_id,
                AttendanceMakeupRequest.work_day == day,
                AttendanceMakeupRequest.punch_type == pt,
                AttendanceMakeupRequest.status == "approved",
            )
        )
        if approved.scalar_one_or_none():
            raise ValueError("duplicate_approved")

        # 当日已有该类型打卡流水（现场或补卡写入）也不再允许补卡
        existing_rec = await self.db.execute(
            select(AttendanceRecord.id).where(
                AttendanceRecord.owner_id == self.owner_id,
                AttendanceRecord.punch_day == day,
                AttendanceRecord.punch_type == pt,
            ).limit(1)
        )
        if existing_rec.scalar_one_or_none():
            raise ValueError("already_punched")

        row = AttendanceMakeupRequest(
            id=str(uuid4()),
            owner_id=self.owner_id,
            work_day=day,
            punch_type=pt,
            requested_at=req_at,
            reason=reason_s[:2000],
            status="pending",
            approval_backend="local",
        )
        self.db.add(row)
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ValueError("duplicate_pending") from exc
        await self.db.refresh(row)
        return self._to_dict(row)

    async def list(
        self,
        *,
        scope: AttendanceScope = AttendanceScope.SELF,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        stmt = (
            select(AttendanceMakeupRequest)
            .order_by(AttendanceMakeupRequest.created_at.desc())
            .limit(limit)
        )
        if not scope_is_cross_owner(scope):
            stmt = stmt.where(AttendanceMakeupRequest.owner_id == self.owner_id)
        if status:
            stmt = stmt.where(AttendanceMakeupRequest.status == status.strip().lower())
        result = await self.db.execute(stmt)
        return [self._to_dict(r) for r in result.scalars().all()]

    async def review(
        self,
        *,
        request_id: str,
        reviewer_id: str,
        approve: bool,
        comment: str = "",
        allow_self_review: bool = False,
    ) -> dict:
        result = await self.db.execute(
            select(AttendanceMakeupRequest)
            .where(AttendanceMakeupRequest.id == request_id)
            .with_for_update()
        )
        row = result.scalar_one_or_none()
        if not row:
            raise ValueError("not_found")
        if row.status != "pending":
            raise ValueError("already_reviewed")
        # 默认禁止自审；仅管理员（allow_self_review=True）可审自己的单
        if row.owner_id == reviewer_id and not allow_self_review:
            raise ValueError("self_review_denied")

        now = datetime.now(timezone.utc)
        row.reviewer_id = reviewer_id
        row.review_comment = (comment or "").strip()[:2000]
        row.reviewed_at = now
        row.status = "approved" if approve else "rejected"

        extra: dict = {"applied": False, "apply_note": ""}
        if approve:
            extra = await self._apply_approved_makeup(row)

        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            logger.warning("makeup review integrity conflict id=%s: %s", request_id, exc)
            raise ValueError("apply_conflict") from exc
        await self.db.refresh(row)
        return self._to_dict(row, extra=extra)

    async def delete_own(self, request_id: str) -> dict:
        """管理员删除自己的补卡申请记录（不回滚已落库打卡流水）。"""
        result = await self.db.execute(
            select(AttendanceMakeupRequest).where(AttendanceMakeupRequest.id == request_id)
        )
        row = result.scalar_one_or_none()
        if not row or row.owner_id != self.owner_id:
            raise ValueError("not_found")
        rid = row.id
        await self.db.delete(row)
        await self.db.commit()
        return {"id": rid, "deleted": True}

    async def _apply_approved_makeup(self, row: AttendanceMakeupRequest) -> dict:
        """写入成功流水并由 Calculator 唯一重算 Daily。返回 applied 元数据。"""
        calc = AttendanceCalculator(self.db)
        site = (
            await self.db.execute(
                select(AttendanceSite)
                .where(AttendanceSite.enabled.is_(True))
                .order_by(AttendanceSite.created_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()

        existing = await self.db.execute(
            select(AttendanceRecord)
            .where(
                AttendanceRecord.owner_id == row.owner_id,
                AttendanceRecord.punch_type == row.punch_type,
                AttendanceRecord.punch_day == row.work_day,
            )
            .with_for_update()
        )
        if existing.scalar_one_or_none():
            await calc.recalculate(row.owner_id, row.work_day)
            return {
                "applied": False,
                "apply_note": "already_punched",
            }

        shift = await calc.resolve_shift(row.owner_id, row.work_day)
        punch_at = row.requested_at
        if punch_at.tzinfo is None:
            punch_at = punch_at.replace(tzinfo=timezone.utc)

        record = AttendanceRecord(
            id=str(uuid4()),
            owner_id=row.owner_id,
            punch_type=row.punch_type,
            punched_at=punch_at,
            punch_day=row.work_day,
            lat=float(site.lat) if site else 0.0,
            lng=float(site.lng) if site else 0.0,
            distance_m=0.0,
            site_id=site.id if site else None,
            face_score=None,
            face_object_key="",
            liveness_ok=True,
            is_late=False,
            is_early_leave=False,
            time_status="makeup",
            shift_id=shift.id,
            client="makeup",
            device_info={"source": "makeup", "makeup_id": row.id},
        )
        try:
            async with self.db.begin_nested():
                self.db.add(record)
                await self.db.flush()
        except IntegrityError:
            await calc.recalculate(row.owner_id, row.work_day)
            return {"applied": False, "apply_note": "already_punched"}
        await calc.recalculate(row.owner_id, row.work_day)
        return {"applied": True, "apply_note": "record_created"}


class AttendanceAppealService:
    """申诉为状态流转单据；通过不自动改 Daily（纠偏走补卡）。"""

    def __init__(self, db: AsyncSession, owner_id: str):
        self.db = db
        self.owner_id = owner_id

    def _to_dict(self, row: AttendanceAppeal) -> dict:
        return {
            "id": row.id,
            "owner_id": row.owner_id,
            "work_day": row.work_day,
            "event_id": row.event_id or None,
            "reason": row.reason,
            "status": row.status,
            "reviewer_id": row.reviewer_id or None,
            "review_comment": row.review_comment or "",
            "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }

    async def create(self, *, work_day: str, reason: str, event_id: str = "") -> dict:
        day = parse_work_day(work_day)
        reason_s = (reason or "").strip()
        if len(reason_s) < 2:
            raise ValueError("reason_required")
        calc = AttendanceCalculator(self.db)
        org = await calc.get_org_settings()
        tz = org.get("timezone") or "Asia/Shanghai"
        today = punch_day_for(datetime.now(timezone.utc), tz)
        d = date.fromisoformat(day)
        t = date.fromisoformat(today)
        if d < t - timedelta(days=MAKEUP_DAY_LOOKBACK) or d > t:
            raise ValueError("date_out_of_range")

        eid = (event_id or "").strip()
        if eid:
            from app.models.attendance import AttendanceEvent

            ev = await self.db.execute(
                select(AttendanceEvent).where(
                    AttendanceEvent.id == eid,
                    AttendanceEvent.owner_id == self.owner_id,
                )
            )
            if ev.scalar_one_or_none() is None:
                raise ValueError("event_not_found")

        row = AttendanceAppeal(
            id=str(uuid4()),
            owner_id=self.owner_id,
            work_day=day,
            event_id=eid,
            reason=reason_s[:2000],
            status="pending",
        )
        self.db.add(row)
        await self.db.commit()
        await self.db.refresh(row)
        return self._to_dict(row)

    async def list(
        self,
        *,
        scope: AttendanceScope = AttendanceScope.SELF,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        stmt = select(AttendanceAppeal).order_by(AttendanceAppeal.created_at.desc()).limit(limit)
        if not scope_is_cross_owner(scope):
            stmt = stmt.where(AttendanceAppeal.owner_id == self.owner_id)
        if status:
            stmt = stmt.where(AttendanceAppeal.status == status.strip().lower())
        result = await self.db.execute(stmt)
        return [self._to_dict(r) for r in result.scalars().all()]

    async def review(
        self,
        *,
        appeal_id: str,
        reviewer_id: str,
        approve: bool,
        comment: str = "",
        allow_self_review: bool = False,
    ) -> dict:
        result = await self.db.execute(
            select(AttendanceAppeal).where(AttendanceAppeal.id == appeal_id).with_for_update()
        )
        row = result.scalar_one_or_none()
        if not row:
            raise ValueError("not_found")
        if row.status != "pending":
            raise ValueError("already_reviewed")
        if row.owner_id == reviewer_id:
            raise ValueError("self_review_denied")
        row.reviewer_id = reviewer_id
        row.review_comment = (comment or "").strip()[:2000]
        row.reviewed_at = datetime.now(timezone.utc)
        row.status = "approved" if approve else "rejected"
        await self.db.commit()
        await self.db.refresh(row)
        return self._to_dict(row)
