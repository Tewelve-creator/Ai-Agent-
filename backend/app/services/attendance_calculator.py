"""AttendanceCalculator：Daily 唯一计算与写入入口。"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attendance import (
    AttendanceDaily,
    AttendanceRecord,
    AttendanceSettings,
    AttendanceShift,
    AttendanceUserShiftDefault,
)
from app.services.attendance_rules import (
    SHIFT_STANDARD_ID,
    early_leave_minutes_for,
    late_minutes_for,
    parse_work_day,
    punch_day_for,
    settings_to_dict,
    shift_to_dict,
    to_local,
)

logger = logging.getLogger("app.attendance.calculator")


class AttendanceCalculator:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_org_settings(self) -> dict:
        result = await self.db.execute(
            select(AttendanceSettings)
            .where(AttendanceSettings.enabled.is_(True))
            .order_by(AttendanceSettings.created_at.asc())
            .limit(1)
        )
        return settings_to_dict(result.scalar_one_or_none())

    async def get_shift_by_id(self, shift_id: str) -> AttendanceShift | None:
        result = await self.db.execute(select(AttendanceShift).where(AttendanceShift.id == shift_id))
        return result.scalar_one_or_none()

    async def get_standard_shift(self) -> AttendanceShift | None:
        result = await self.db.execute(
            select(AttendanceShift).where(
                AttendanceShift.code == "standard",
                AttendanceShift.enabled.is_(True),
            )
        )
        row = result.scalar_one_or_none()
        if row:
            return row
        result = await self.db.execute(select(AttendanceShift).where(AttendanceShift.id == SHIFT_STANDARD_ID))
        return result.scalar_one_or_none()

    async def resolve_shift(self, owner_id: str, work_day: str) -> AttendanceShift:
        """effective_from <= work_day 的最新默认班次；否则标准班。"""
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
            shift = await self.get_shift_by_id(default.shift_id)
            if shift and shift.enabled:
                return shift
        standard = await self.get_standard_shift()
        if not standard:
            raise ValueError("shift_unavailable")
        return standard

    async def list_shifts(self) -> list[dict]:
        result = await self.db.execute(
            select(AttendanceShift)
            .where(AttendanceShift.enabled.is_(True))
            .order_by(AttendanceShift.code.asc())
        )
        return [shift_to_dict(s) for s in result.scalars().all() if s]

    async def lock_or_create_daily(self, owner_id: str, work_day: str) -> AttendanceDaily:
        """串行化同一人同一日的打卡：先锁 Daily 行；不存在则创建占位再锁。"""
        result = await self.db.execute(
            select(AttendanceDaily)
            .where(
                AttendanceDaily.owner_id == owner_id,
                AttendanceDaily.work_day == work_day,
            )
            .with_for_update()
        )
        daily = result.scalar_one_or_none()
        if daily is not None:
            return daily

        shift = await self.resolve_shift(owner_id, work_day)
        daily = AttendanceDaily(
            id=str(uuid4()),
            owner_id=owner_id,
            work_day=work_day,
            shift_id=shift.id,
            status="absent",
        )
        self.db.add(daily)
        try:
            async with self.db.begin_nested():
                await self.db.flush()
        except IntegrityError:
            pass

        result = await self.db.execute(
            select(AttendanceDaily)
            .where(
                AttendanceDaily.owner_id == owner_id,
                AttendanceDaily.work_day == work_day,
            )
            .with_for_update()
        )
        locked = result.scalar_one_or_none()
        if locked is None:
            raise ValueError("calc_conflict")
        return locked

    async def recalculate(self, owner_id: str, work_day: str) -> AttendanceDaily:
        """根据当日成功流水重算 Daily（唯一写入口）。

        已有 Daily 保留原 shift_id（换班不改历史日）；新建才 resolve 默认班次。
        调用方应先 lock_or_create_daily，或本方法自行加锁。
        """
        org = await self.get_org_settings()
        tz = org.get("timezone") or "Asia/Shanghai"

        daily = await self.lock_or_create_daily(owner_id, work_day)
        shift = await self.get_shift_by_id(daily.shift_id)
        if not shift:
            # 历史 shift 被删：用当前解析班次做分钟计算，但不改写 Daily.shift_id
            shift = await self.resolve_shift(owner_id, work_day)

        shift_d = shift_to_dict(shift) or {}

        result = await self.db.execute(
            select(AttendanceRecord)
            .where(
                AttendanceRecord.owner_id == owner_id,
                AttendanceRecord.punch_day == work_day,
            )
            .order_by(AttendanceRecord.punched_at.asc())
        )
        rows = list(result.scalars().all())
        ins = [r for r in rows if r.punch_type == "in"]
        outs = [r for r in rows if r.punch_type == "out"]
        # 首次签到 + 末次签退（兼容 max_punch_* > 1）
        check_in = ins[0] if ins else None
        check_out = outs[-1] if outs else None

        late_m = 0
        early_m = 0
        work_m: int | None = None
        if check_in and check_in.punched_at:
            late_m = late_minutes_for(to_local(check_in.punched_at, tz), shift_d)
        if check_out and check_out.punched_at:
            early_m = early_leave_minutes_for(to_local(check_out.punched_at, tz), shift_d)
        if check_in and check_out and check_in.punched_at and check_out.punched_at:
            work_m = max(0, int((check_out.punched_at - check_in.punched_at).total_seconds() // 60))

        if check_in and check_out:
            status = "complete"
        elif not check_in and not check_out:
            status = "absent"
        else:
            status = "pending"

        now = datetime.now(timezone.utc)
        daily.check_in_at = check_in.punched_at if check_in else None
        daily.check_out_at = check_out.punched_at if check_out else None
        daily.work_minutes = work_m
        daily.late_minutes = late_m
        daily.early_leave_minutes = early_m
        daily.is_late = late_m > 0
        daily.is_early_leave = early_m > 0
        daily.status = status
        daily.calculated_at = now
        await self.db.flush()
        return daily

    async def assert_shift_target_allowed(self, *, owner_id: str) -> str | None:
        """目标须在组织成员表；ATTENDANCE_SHIFT_ALLOW_PREHIRE=true 时可跳过。"""
        from app.core.config import get_settings
        from app.models.org import OrgDepartmentMember

        mem = (
            await self.db.execute(
                select(OrgDepartmentMember).where(OrgDepartmentMember.owner_id == owner_id).limit(1)
            )
        ).scalar_one_or_none()
        if mem:
            return mem.phone
        if bool(get_settings().attendance_shift_allow_prehire):
            return None
        raise ValueError("target_not_org_member")

    async def set_user_default_shift(
        self,
        *,
        owner_id: str,
        shift_id: str,
        effective_from: str | None = None,
        allow_backdate: bool = True,
    ) -> dict:
        shift = await self.get_shift_by_id(shift_id)
        if not shift or not shift.enabled:
            raise ValueError("invalid_shift")
        org = await self.get_org_settings()
        tz = org.get("timezone") or "Asia/Shanghai"
        today = punch_day_for(datetime.now(timezone.utc), tz)
        if effective_from:
            day = parse_work_day(effective_from)
        else:
            day = today
        today_d = date.fromisoformat(today)
        day_d = date.fromisoformat(day)
        if abs((day_d - today_d).days) > 365:
            raise ValueError("effective_from_out_of_range")
        if not allow_backdate and day_d < today_d:
            raise ValueError("effective_from_backdate_denied")

        existing = await self.db.execute(
            select(AttendanceUserShiftDefault)
            .where(
                AttendanceUserShiftDefault.owner_id == owner_id,
                AttendanceUserShiftDefault.effective_from == day,
            )
            .with_for_update()
        )
        row = existing.scalar_one_or_none()
        if row:
            row.shift_id = shift.id
        else:
            row = AttendanceUserShiftDefault(
                id=str(uuid4()),
                owner_id=owner_id,
                shift_id=shift.id,
                effective_from=day,
            )
            self.db.add(row)
            try:
                async with self.db.begin_nested():
                    await self.db.flush()
            except IntegrityError:
                result = await self.db.execute(
                    select(AttendanceUserShiftDefault)
                    .where(
                        AttendanceUserShiftDefault.owner_id == owner_id,
                        AttendanceUserShiftDefault.effective_from == day,
                    )
                    .with_for_update()
                )
                row = result.scalar_one_or_none()
                if row is None:
                    raise ValueError("shift_default_conflict") from None
                row.shift_id = shift.id

        await self.db.flush()
        phone = await self._phone_for_owner(owner_id)
        return {
            "id": row.id,
            "owner_id": owner_id,
            "shift_id": shift.id,
            "effective_from": day,
            "shift_code": shift.code,
            "shift_name": shift.name,
            "phone": phone,
            "is_current": day <= today,
            "as_of": today,
        }

    async def _phone_for_owner(self, owner_id: str) -> str | None:
        try:
            from app.models.org import OrgDepartmentMember

            mem = (
                await self.db.execute(
                    select(OrgDepartmentMember).where(OrgDepartmentMember.owner_id == owner_id).limit(1)
                )
            ).scalar_one_or_none()
            return mem.phone if mem else None
        except Exception:  # noqa: BLE001
            return None

    async def clear_user_default_shifts(self, *, owner_id: str) -> dict:
        """删除该员工全部默认班次配置，恢复隐式标准班。"""
        existing = await self.db.execute(
            select(AttendanceUserShiftDefault)
            .where(AttendanceUserShiftDefault.owner_id == owner_id)
            .with_for_update()
        )
        rows = list(existing.scalars().all())
        phone = await self._phone_for_owner(owner_id)
        for row in rows:
            await self.db.delete(row)
        await self.db.flush()
        return {"owner_id": owner_id, "deleted": len(rows), "phone": phone}

    async def list_user_default_shifts(
        self,
        *,
        limit: int = 100,
        as_of: str | None = None,
        mode: str = "current",
        org_members_only: bool = False,
    ) -> list[dict]:
        """管理员列表。

        mode=current（默认）：每人一行——今日已生效配置；若尚无生效行则展示最近未来排期。
        mode=history：按生效日倒序的原始历史行（最多 limit 条）。
        org_members_only：仅返回组织成员的配置，避免幽灵号/组织外 PII 泄漏（管理端应传 True）。
        """
        from app.models.org import OrgDepartmentMember

        lim = max(1, min(int(limit or 100), 500))
        org = await self.get_org_settings()
        tz = org.get("timezone") or "Asia/Shanghai"
        as_of_day = parse_work_day(as_of) if as_of else punch_day_for(datetime.now(timezone.utc), tz)
        mode_norm = (mode or "current").strip().lower()
        if mode_norm not in {"current", "history"}:
            raise ValueError("invalid_list_mode")

        member_rows = (await self.db.execute(select(OrgDepartmentMember))).scalars().all()
        phone_map = {m.owner_id: m.phone for m in member_rows}
        org_owner_ids = set(phone_map.keys())

        if mode_norm == "history":
            stmt = select(AttendanceUserShiftDefault).order_by(
                AttendanceUserShiftDefault.effective_from.desc(),
                AttendanceUserShiftDefault.created_at.desc(),
            )
            if org_members_only and org_owner_ids:
                stmt = stmt.where(AttendanceUserShiftDefault.owner_id.in_(list(org_owner_ids)))
            elif org_members_only and not org_owner_ids:
                return []
            result = await self.db.execute(stmt.limit(lim))
            rows = list(result.scalars().all())
            picked: list[tuple[AttendanceUserShiftDefault, bool]] = [
                (r, r.effective_from <= as_of_day) for r in rows
            ]
        else:
            stmt = select(AttendanceUserShiftDefault).order_by(
                AttendanceUserShiftDefault.owner_id.asc(),
                AttendanceUserShiftDefault.effective_from.desc(),
                AttendanceUserShiftDefault.created_at.desc(),
            )
            if org_members_only and org_owner_ids:
                stmt = stmt.where(AttendanceUserShiftDefault.owner_id.in_(list(org_owner_ids)))
            elif org_members_only and not org_owner_ids:
                return []
            result = await self.db.execute(stmt)
            by_owner: dict[str, list[AttendanceUserShiftDefault]] = {}
            for r in result.scalars().all():
                by_owner.setdefault(r.owner_id, []).append(r)
            picked = []
            for items in by_owner.values():
                current = next((x for x in items if x.effective_from <= as_of_day), None)
                if current is not None:
                    picked.append((current, True))
                    continue
                futures = sorted(
                    (x for x in items if x.effective_from > as_of_day),
                    key=lambda x: (x.effective_from, x.id),
                )
                if futures:
                    picked.append((futures[0], False))
            picked.sort(key=lambda t: (t[0].effective_from, t[0].id), reverse=True)
            picked = picked[:lim]

        if not picked:
            return []
        shift_ids = {r.shift_id for r, _ in picked}
        shifts = (
            await self.db.execute(select(AttendanceShift).where(AttendanceShift.id.in_(list(shift_ids))))
        ).scalars().all()
        shift_map = {s.id: s for s in shifts}
        out: list[dict] = []
        for r, is_current in picked:
            s = shift_map.get(r.shift_id)
            # 仅对组织成员回传手机号；非成员（prehire 旁路历史）不泄漏 owner 以外的 PII
            phone = phone_map.get(r.owner_id)
            out.append(
                {
                    "id": r.id,
                    "owner_id": r.owner_id,
                    "shift_id": r.shift_id,
                    "effective_from": r.effective_from,
                    "shift_code": s.code if s else None,
                    "shift_name": s.name if s else None,
                    "phone": phone,
                    "is_current": is_current,
                    "as_of": as_of_day,
                }
            )
        return out
