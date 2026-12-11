"""考勤 / 生物认证 ORM（Attendance Service 底座）。"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.models.base import Base

JsonType = JSON().with_variant(JSONB(), "postgresql")


def _uuid() -> str:
    return str(uuid4())


class AttendanceSite(Base):
    __tablename__ = "attendance_sites"
    __table_args__ = {"comment": "办公地点 / 电子围栏"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="保定理工学院东院")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    radius_m: Mapped[float] = mapped_column(Float, nullable=False, default=500.0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BiometricProfile(Base):
    """生物认证档案：仅元数据，特征在 MinIO。"""

    __tablename__ = "biometric_profiles"
    __table_args__ = {"comment": "生物认证档案（人脸等）"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    modality: Mapped[str] = mapped_column(String(32), nullable=False, default="face")
    object_key: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    feature_object_key: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    feature_version: Mapped[str] = mapped_column(String(64), nullable=False, default="blockmean-v1")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)
    enrolled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AttendanceRecord(Base):
    """成功打卡记录（不含 reject）。"""

    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint("owner_id", "punch_type", "punch_day", name="uq_attendance_records_owner_type_day"),
        {"comment": "考勤成功记录"},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    punch_type: Mapped[str] = mapped_column(String(8), nullable=False, index=True)  # in/out
    punched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    # 业务日 YYYY-MM-DD（与查重窗口一致，用于唯一约束防并发双写）
    punch_day: Mapped[str] = mapped_column(String(10), nullable=False, default="", index=True)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    distance_m: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    face_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    face_object_key: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    liveness_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # 轻量规则判定结果（迟到/早退）；复杂排班后续 Phase 扩展
    is_late: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_early_leave: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    time_status: Mapped[str] = mapped_column(String(32), nullable=False, default="on_time")
    shift_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    client: Mapped[str] = mapped_column(String(64), nullable=False, default="miniprogram")
    device_info: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AttendanceSettings(Base):
    """轻量考勤规则：组织级时区/工作日/每日次数。

    正点与打卡窗口由 attendance_shifts 提供（Phase2）。
    """

    __tablename__ = "attendance_settings"
    __table_args__ = {"comment": "轻量考勤规则配置"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="默认考勤规则")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Shanghai")
    # ISO 星期：1=周一 … 7=周日
    workdays: Mapped[list] = mapped_column(JsonType, nullable=False, default=lambda: [1, 2, 3, 4, 5])
    work_start: Mapped[str] = mapped_column(String(8), nullable=False, default="09:00")
    work_end: Mapped[str] = mapped_column(String(8), nullable=False, default="18:00")
    late_grace_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    early_leave_grace_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    punch_in_window_start: Mapped[str] = mapped_column(String(8), nullable=False, default="06:00")
    punch_in_window_end: Mapped[str] = mapped_column(String(8), nullable=False, default="12:00")
    punch_out_window_start: Mapped[str] = mapped_column(String(8), nullable=False, default="16:00")
    punch_out_window_end: Mapped[str] = mapped_column(String(8), nullable=False, default="23:59")
    max_punch_in_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_punch_out_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AttendanceShift(Base):
    """班次模板：标准班 / 早班 / 晚班。"""

    __tablename__ = "attendance_shifts"
    __table_args__ = {"comment": "考勤班次模板"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    work_start: Mapped[str] = mapped_column(String(8), nullable=False)
    work_end: Mapped[str] = mapped_column(String(8), nullable=False)
    late_grace_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    early_leave_grace_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    punch_in_window_start: Mapped[str] = mapped_column(String(8), nullable=False)
    punch_in_window_end: Mapped[str] = mapped_column(String(8), nullable=False)
    punch_out_window_start: Mapped[str] = mapped_column(String(8), nullable=False)
    punch_out_window_end: Mapped[str] = mapped_column(String(8), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AttendanceUserShiftDefault(Base):
    """员工默认班次（带生效日，支持换班不改历史）。"""

    __tablename__ = "attendance_user_shift_defaults"
    __table_args__ = (
        UniqueConstraint("owner_id", "effective_from", name="uq_attendance_user_shift_defaults_owner_from"),
        {"comment": "员工默认班次归属"},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    shift_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    effective_from: Mapped[str] = mapped_column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AttendanceDaily(Base):
    """日汇总：Calculator 唯一写入；Query/Agent 只读。"""

    __tablename__ = "attendance_daily"
    __table_args__ = (
        UniqueConstraint("owner_id", "work_day", name="uq_attendance_daily_owner_day"),
        {"comment": "考勤日汇总"},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    work_day: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    shift_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    check_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    work_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    late_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    early_leave_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_late: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_early_leave: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 仅完成度：pending | complete | absent
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AttendanceEvent(Base):
    """失败与过程事件（供异常分析 / AI）。"""

    __tablename__ = "attendance_events"
    __table_args__ = {"comment": "考勤失败与过程事件"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    punch_type: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    face_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    detail: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)
    device_info: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class AttendanceAuditLog(Base):
    """审计日志：每次 punch/enroll 尝试。"""

    __tablename__ = "attendance_audit_logs"
    __table_args__ = {"comment": "考勤审计日志"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    reason_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    geo_distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    face_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    payload_snapshot: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class AttendanceMakeupRequest(Base):
    """补卡申请（考勤域内审批，不接 OA）。"""

    __tablename__ = "attendance_makeup_requests"
    __table_args__ = {"comment": "考勤补卡申请"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    work_day: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    punch_type: Mapped[str] = mapped_column(String(8), nullable=False, default="in")  # in/out
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # pending | approved | rejected
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    reviewer_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    review_comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # local | workflow（预留）
    approval_backend: Mapped[str] = mapped_column(String(32), nullable=False, default="local")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AttendanceAppeal(Base):
    """异常申诉（人脸失败/定位异常等说明）。"""

    __tablename__ = "attendance_appeals"
    __table_args__ = {"comment": "考勤异常申诉"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    work_day: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    event_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    reviewer_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    review_comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
