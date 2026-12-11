"""Attendance Service：签到/签退业务编排（调用 Biometric + Geofence）。"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.attendance import (
    AttendanceAuditLog,
    AttendanceEvent,
    AttendanceRecord,
    AttendanceSettings,
    AttendanceSite,
)
from app.services import domain_events as events
from app.services.attendance_calculator import AttendanceCalculator
from app.services.attendance_events import event_type_for_reason, success_event_type
from app.services.attendance_rules import (
    evaluate_punch_rules,
    punch_day_for,
    settings_to_dict,
    shift_to_dict,
)
from app.services.biometric_service import BiometricService

logger = logging.getLogger("app.attendance")


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


class AttendanceService:
    def __init__(self, db: AsyncSession, owner_id: str):
        self.db = db
        self.owner_id = owner_id
        self.bio = BiometricService(db)

    def _require_biometric(self) -> bool:
        return bool(getattr(get_settings(), "attendance_require_biometric", True))

    async def get_rules(self) -> dict[str, Any]:
        result = await self.db.execute(
            select(AttendanceSettings)
            .where(AttendanceSettings.enabled.is_(True))
            .order_by(AttendanceSettings.created_at.asc())
            .limit(1)
        )
        row = result.scalar_one_or_none()
        return settings_to_dict(row)

    async def _active_site(self) -> AttendanceSite | None:
        result = await self.db.execute(
            select(AttendanceSite).where(AttendanceSite.enabled.is_(True)).order_by(AttendanceSite.created_at.asc()).limit(1)
        )
        return result.scalar_one_or_none()

    async def _write_audit(
        self,
        *,
        action: str,
        outcome: str,
        reason_code: str = "",
        reason_message: str = "",
        geo_distance_m: float | None = None,
        face_score: float | None = None,
        threshold: float | None = None,
        request_id: str = "",
        payload_snapshot: dict | None = None,
        audit_owner_id: str | None = None,
    ) -> None:
        self.db.add(
            AttendanceAuditLog(
                id=str(uuid4()),
                owner_id=audit_owner_id or self.owner_id,
                action=action,
                outcome=outcome,
                reason_code=reason_code,
                reason_message=reason_message,
                geo_distance_m=geo_distance_m,
                face_score=face_score,
                threshold=threshold,
                request_id=request_id or str(uuid4()),
                payload_snapshot=payload_snapshot or {},
            )
        )

    async def _write_event(
        self,
        *,
        event_type: str,
        punch_type: str,
        lat: float | None,
        lng: float | None,
        distance_m: float | None,
        face_score: float | None,
        threshold: float | None,
        detail: dict,
        device_info: dict,
    ) -> None:
        self.db.add(
            AttendanceEvent(
                id=str(uuid4()),
                owner_id=self.owner_id,
                event_type=event_type,
                punch_type=punch_type,
                lat=lat,
                lng=lng,
                distance_m=distance_m,
                face_score=face_score,
                threshold=threshold,
                detail=detail,
                device_info=device_info or {},
            )
        )

    async def enroll_face(self, image_bytes: bytes, device_info: dict | None = None) -> dict:
        request_id = str(uuid4())
        try:
            profile, stale_keys = await self.bio.enroll(
                owner_id=self.owner_id, image_bytes=image_bytes
            )
            await self._write_audit(
                action="enroll",
                outcome="success",
                reason_code="",
                reason_message="enrolled",
                request_id=request_id,
                payload_snapshot={"device": device_info or {}, "profile_id": profile.id},
            )
            await self.db.commit()
            # 旧档案对象必须在 commit 成功后删除：若先删后回滚，
            # DB 中旧档案仍 active 而对象已丢，该用户将永远 feature_stale
            if stale_keys:
                await self.bio.purge_objects(stale_keys)
            events.publish_named(
                events.BIOMETRIC_ENROLLED,
                owner_id=self.owner_id,
                profile_id=profile.id,
                modality=profile.modality,
            )
            return {
                "enrolled": True,
                "profile_id": profile.id,
                "feature_version": profile.feature_version,
                "enrolled_at": profile.enrolled_at.isoformat() if profile.enrolled_at else None,
            }
        except ValueError as exc:
            await self.db.rollback()
            code = str(exc) or "quality_fail"
            await self._write_audit(
                action="enroll",
                outcome="reject",
                reason_code=code,
                reason_message=code,
                request_id=request_id,
                payload_snapshot={"device": device_info or {}},
            )
            await self.db.commit()
            raise
        except IntegrityError as exc:
            await self.db.rollback()
            await self._write_audit(
                action="enroll",
                outcome="reject",
                reason_code="enroll_conflict",
                reason_message="并发录入冲突，请重试",
                request_id=request_id,
                payload_snapshot={"device": device_info or {}},
            )
            await self.db.commit()
            raise ValueError("enroll_conflict") from exc

    async def biometric_status(self) -> dict:
        return await self.bio.status(self.owner_id)

    async def punch(
        self,
        *,
        punch_type: str,
        lat: float | None,
        lng: float | None,
        image_bytes: bytes | None,
        device_info: dict | None = None,
        client: str = "miniprogram",
    ) -> dict[str, Any]:
        punch_type = "out" if punch_type == "out" else "in"
        action = "punch_out" if punch_type == "out" else "punch_in"
        device_info = device_info or {}
        request_id = str(uuid4())
        now = datetime.now(timezone.utc)

        async def reject(code: str, message: str, **extra: Any) -> dict[str, Any]:
            distance = extra.get("distance_m")
            score = extra.get("face_score")
            thr = extra.get("threshold")
            await self._write_event(
                event_type=event_type_for_reason(code, punch_type=punch_type),
                punch_type=punch_type,
                lat=lat,
                lng=lng,
                distance_m=distance,
                face_score=score,
                threshold=thr,
                detail={"message": message, **{k: v for k, v in extra.items() if k not in {"distance_m", "face_score", "threshold"}}},
                device_info=device_info,
            )
            await self._write_audit(
                action=action,
                outcome="reject",
                reason_code=code,
                reason_message=message,
                geo_distance_m=distance,
                face_score=score,
                threshold=thr,
                request_id=request_id,
                payload_snapshot={"type": punch_type, "lat": lat, "lng": lng, "client": client},
            )
            await self.db.commit()
            events.publish_named(
                events.ATTENDANCE_REJECTED,
                owner_id=self.owner_id,
                punch_type=punch_type,
                reason_code=code,
                reason_message=message,
            )
            return {
                "ok": False,
                "reason_code": code,
                "message": message,
                "distance_m": distance,
                # P3：失败响应不回传分数/阈值，防探测；真因在审计
                "face_score": None,
                "threshold": None,
            }

        # ---- 班次 + 组织规则：工作日 / 窗口 / 迟到早退分钟 ----
        calc = AttendanceCalculator(self.db)
        org = await self.get_rules()
        provisional_day = punch_day_for(now, org.get("timezone") or "Asia/Shanghai")
        try:
            shift_row = await calc.resolve_shift(self.owner_id, provisional_day)
        except ValueError as exc:
            code = str(exc) or "shift_unavailable"
            if code == "shift_unavailable":
                return await reject("shift_unavailable", "班次未配置，请联系管理员")
            return await reject("rules_invalid", "考勤规则配置无效")
        shift = shift_to_dict(shift_row) or {}
        rule_eval = evaluate_punch_rules(org=org, shift=shift, punch_type=punch_type, now=now)
        if not rule_eval.ok:
            return await reject(rule_eval.reason_code, rule_eval.message)

        if lat is None or lng is None:
            return await reject("geo_out_of_range", "缺少定位信息")

        site = await self._active_site()
        if not site:
            return await reject("geo_out_of_range", "未配置办公地点")

        distance_m = _haversine_m(lat, lng, site.lat, site.lng)
        if distance_m > float(site.radius_m):
            return await reject(
                "geo_out_of_range",
                f"不在围栏内（距离 {distance_m:.0f}m，允许 {site.radius_m:.0f}m）",
                distance_m=distance_m,
                site_id=site.id,
            )

        face_score: float | None = None
        threshold: float | None = None
        face_object_key = ""
        liveness_ok = True
        require_bio = self._require_biometric()

        if require_bio:
            if not image_bytes:
                return await reject(
                    "missing_face",
                    "请现场拍摄人脸后再提交打卡",
                    distance_m=distance_m,
                )
            verify = await self.bio.verify(owner_id=self.owner_id, image_bytes=image_bytes)
            face_score = verify.score
            threshold = verify.threshold
            face_object_key = verify.face_object_key
            if not verify.ok:
                code = verify.reason or "face_mismatch"
                return await reject(
                    code,
                    {
                        "not_enrolled": "核验未通过，请先完成人脸录入",
                        "feature_stale": "人脸特征已升级，请重新录入后再打卡",
                        "model_missing": "人脸识别模型未就绪，请联系管理员部署 SFace 模型",
                        "face_mismatch": "核验未通过：请正对镜头、光线充足后重拍；本人仍失败请重新录入人脸",
                        "quality_fail": "人脸不够清晰，请靠近镜头、提高亮度后重拍",
                        "too_dark": "画面过暗或未拍到脸，请面向光源、正对镜头后重拍",
                        "no_face": "未检测到人脸，请正对镜头、光线充足后重拍",
                        "missing_face": "请现场拍摄人脸后再提交打卡",
                        "feature_stale": "人脸特征已升级，请重新录入后再打卡",
                    }.get(code, "核验未通过，请重试"),
                    distance_m=distance_m,
                    face_score=face_score,
                    threshold=threshold,
                )
        elif image_bytes:
            from app.services.biometric_service import quality_check

            q = quality_check(image_bytes)
            liveness_ok = q.ok

        # 业务规则：同日同类型不可重复；签退前须有签到（次数由 settings.max_* 约束，默认 1）
        punch_day = rule_eval.punch_day or provisional_day
        try:
            # 先锁当日 Daily，串行化 in/out，降低 missing_check_in TOCTOU 与 Daily 丢端
            await calc.lock_or_create_daily(self.owner_id, punch_day)
        except ValueError as exc:
            code = str(exc) or "calc_conflict"
            return await reject(
                code if code in {"calc_conflict", "shift_unavailable"} else "calc_conflict",
                "日汇总冲突，请稍后重试" if code == "calc_conflict" else "班次未配置，请联系管理员",
                distance_m=distance_m,
                face_score=face_score,
                threshold=threshold,
            )

        max_times = (
            int(org.get("max_punch_out_per_day") or 1)
            if punch_type == "out"
            else int(org.get("max_punch_in_per_day") or 1)
        )
        existing = await self.db.execute(
            select(AttendanceRecord).where(
                AttendanceRecord.owner_id == self.owner_id,
                AttendanceRecord.punch_type == punch_type,
                AttendanceRecord.punch_day == punch_day,
            )
        )
        already = list(existing.scalars().all())
        if len(already) >= max(1, max_times):
            return await reject(
                "duplicate",
                "今日已完成该类型打卡",
                distance_m=distance_m,
                face_score=face_score,
                threshold=threshold,
            )

        if punch_type == "out":
            check_in = await self.db.execute(
                select(AttendanceRecord)
                .where(
                    AttendanceRecord.owner_id == self.owner_id,
                    AttendanceRecord.punch_type == "in",
                    AttendanceRecord.punch_day == punch_day,
                )
                .with_for_update()
            )
            if not check_in.scalar_one_or_none():
                return await reject(
                    "missing_check_in",
                    "请先完成上班打卡",
                    distance_m=distance_m,
                    face_score=face_score,
                    threshold=threshold,
                )

        late_m = int(rule_eval.late_minutes or 0)
        early_m = int(rule_eval.early_leave_minutes or 0)
        success_msg = "打卡成功"
        if late_m > 0:
            success_msg = f"打卡成功（迟到 {late_m} 分钟）"
        elif early_m > 0:
            success_msg = f"打卡成功（早退 {early_m} 分钟）"

        record = AttendanceRecord(
            id=str(uuid4()),
            owner_id=self.owner_id,
            punch_type=punch_type,
            punched_at=now,
            punch_day=punch_day,
            lat=lat,
            lng=lng,
            distance_m=distance_m,
            site_id=site.id,
            face_score=face_score,
            face_object_key=face_object_key,
            liveness_ok=liveness_ok,
            is_late=bool(rule_eval.is_late),
            is_early_leave=bool(rule_eval.is_early_leave),
            time_status=rule_eval.time_status or "on_time",
            shift_id=shift_row.id,
            client=client or "miniprogram",
            device_info=device_info,
        )
        self.db.add(record)
        await self._write_event(
            event_type=success_event_type(punch_type),
            punch_type=punch_type,
            lat=lat,
            lng=lng,
            distance_m=distance_m,
            face_score=face_score,
            threshold=threshold,
            detail={
                "record_id": record.id,
                "time_status": rule_eval.time_status,
                "late_minutes": late_m,
                "early_leave_minutes": early_m,
            },
            device_info=device_info,
        )
        if rule_eval.is_late:
            from app.services.attendance_events import LATE

            await self._write_event(
                event_type=LATE,
                punch_type=punch_type,
                lat=lat,
                lng=lng,
                distance_m=distance_m,
                face_score=face_score,
                threshold=threshold,
                detail={"late_minutes": late_m, "record_id": record.id},
                device_info=device_info,
            )
        if rule_eval.is_early_leave:
            from app.services.attendance_events import EARLY_LEAVE

            await self._write_event(
                event_type=EARLY_LEAVE,
                punch_type=punch_type,
                lat=lat,
                lng=lng,
                distance_m=distance_m,
                face_score=face_score,
                threshold=threshold,
                detail={"early_leave_minutes": early_m, "record_id": record.id},
                device_info=device_info,
            )
        await self._write_audit(
            action=action,
            outcome="success",
            reason_code=rule_eval.time_status if rule_eval.time_status != "on_time" else "",
            reason_message=success_msg,
            geo_distance_m=distance_m,
            face_score=face_score,
            threshold=threshold,
            request_id=request_id,
            payload_snapshot={
                "type": punch_type,
                "record_id": record.id,
                "client": client,
                "time_status": rule_eval.time_status,
                "local_time": rule_eval.local_time,
                "shift_id": shift_row.id,
                "late_minutes": late_m,
                "early_leave_minutes": early_m,
            },
        )
        try:
            await self.db.flush()
            daily = await calc.recalculate(self.owner_id, punch_day)
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            err = str(getattr(exc, "orig", None) or exc).lower()
            if "uq_attendance_daily" in err or "attendance_daily" in err:
                return await reject(
                    "calc_conflict",
                    "日汇总冲突，请稍后重试",
                    distance_m=distance_m,
                    face_score=face_score,
                    threshold=threshold,
                )
            return await reject(
                "duplicate",
                "今日已完成该类型打卡",
                distance_m=distance_m,
                face_score=face_score,
                threshold=threshold,
            )
        except ValueError as exc:
            await self.db.rollback()
            code = str(exc) or "calc_conflict"
            return await reject(
                code if code in {"calc_conflict", "shift_unavailable"} else "calc_conflict",
                "日汇总冲突，请稍后重试" if code != "shift_unavailable" else "班次未配置，请联系管理员",
                distance_m=distance_m,
                face_score=face_score,
                threshold=threshold,
            )

        # commit 后再算一次：兜底并发另一端刚提交的流水
        try:
            daily = await calc.recalculate(self.owner_id, punch_day)
            await self.db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("post-commit recalculate failed owner=%s day=%s", self.owner_id, punch_day)
            await self.db.rollback()

        await self.db.refresh(record)

        event_name = events.ATTENDANCE_CHECKED_OUT if punch_type == "out" else events.ATTENDANCE_CHECKED_IN
        events.publish_named(
            event_name,
            owner_id=self.owner_id,
            record_id=record.id,
            punch_type=punch_type,
            punched_at=record.punched_at.isoformat(),
            time_status=record.time_status,
            shift_id=shift_row.id,
        )

        return {
            "ok": True,
            "reason_code": "",
            "message": success_msg,
            "record_id": record.id,
            "type": punch_type,
            "punched_at": record.punched_at.isoformat(),
            "distance_m": distance_m,
            "face_score": None,
            "threshold": None,
            "site_id": site.id,
            "is_late": bool(record.is_late),
            "is_early_leave": bool(record.is_early_leave),
            "time_status": record.time_status,
            "late_minutes": int(getattr(daily, "late_minutes", None) or late_m),
            "early_leave_minutes": int(getattr(daily, "early_leave_minutes", None) or early_m),
            "shift_id": shift_row.id,
            "shift_code": shift.get("code"),
            "shift_name": shift.get("name"),
            "daily_status": getattr(daily, "status", None),
        }

    async def set_default_shift(
        self,
        shift_id: str,
        effective_from: str | None = None,
        *,
        actor_id: str | None = None,
    ) -> dict:
        calc = AttendanceCalculator(self.db)
        settings = get_settings()
        await calc.assert_shift_target_allowed(owner_id=self.owner_id)
        data = await calc.set_user_default_shift(
            owner_id=self.owner_id,
            shift_id=shift_id,
            effective_from=effective_from,
            allow_backdate=bool(settings.attendance_shift_allow_backdate),
        )
        actor = actor_id or self.owner_id
        await self._write_audit(
            action="shift_default",
            outcome="success",
            reason_code="",
            reason_message="set_default_shift",
            request_id=str(uuid4()),
            audit_owner_id=actor,
            payload_snapshot={
                "actor_id": actor,
                "target_owner_id": self.owner_id,
                "shift_id": data.get("shift_id"),
                "effective_from": data.get("effective_from"),
                "shift_code": data.get("shift_code"),
                "phone": data.get("phone"),
            },
        )
        await self.db.commit()
        return data

    async def clear_default_shifts(self, *, actor_id: str | None = None) -> dict:
        calc = AttendanceCalculator(self.db)
        await calc.assert_shift_target_allowed(owner_id=self.owner_id)
        data = await calc.clear_user_default_shifts(owner_id=self.owner_id)
        actor = actor_id or self.owner_id
        await self._write_audit(
            action="shift_default_clear",
            outcome="success",
            reason_code="",
            reason_message="clear_default_shift",
            request_id=str(uuid4()),
            audit_owner_id=actor,
            payload_snapshot={
                "actor_id": actor,
                "target_owner_id": self.owner_id,
                "deleted": data.get("deleted"),
                "phone": data.get("phone"),
            },
        )
        await self.db.commit()
        return data

    async def list_default_shifts(
        self,
        *,
        limit: int = 100,
        as_of: str | None = None,
        mode: str = "current",
    ) -> list[dict]:
        calc = AttendanceCalculator(self.db)
        return await calc.list_user_default_shifts(
            limit=limit,
            as_of=as_of,
            mode=mode,
            org_members_only=True,
        )
