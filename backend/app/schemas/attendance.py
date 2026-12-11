"""Attendance API schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class BiometricStatusOut(BaseModel):
    enrolled: bool
    modality: str = "face"
    feature_version: str | None = None
    enrolled_at: str | None = None


class AttendanceSettingsOut(BaseModel):
    id: str
    name: str
    timezone: str = "Asia/Shanghai"
    workdays: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    work_start: str = "09:00"
    work_end: str = "18:00"
    late_grace_minutes: int = 0
    early_leave_grace_minutes: int = 0
    punch_in_window_start: str = "06:00"
    punch_in_window_end: str = "12:00"
    punch_out_window_start: str = "16:00"
    punch_out_window_end: str = "23:59"
    max_punch_in_per_day: int = 1
    max_punch_out_per_day: int = 1
    enabled: bool = True
    shift_id: str | None = None
    shift_code: str | None = None
    shift_name: str | None = None


class ShiftOut(BaseModel):
    id: str
    code: str
    name: str
    work_start: str
    work_end: str
    late_grace_minutes: int = 0
    early_leave_grace_minutes: int = 0
    punch_in_window_start: str
    punch_in_window_end: str
    punch_out_window_start: str
    punch_out_window_end: str
    enabled: bool = True


class DailyOut(BaseModel):
    id: str | None = None
    owner_id: str | None = None
    display_id: str | None = None
    work_day: str
    shift_id: str | None = None
    shift_code: str | None = None
    shift_name: str | None = None
    work_start: str | None = None
    work_end: str | None = None
    check_in_at: str | None = None
    check_out_at: str | None = None
    work_minutes: int | None = None
    late_minutes: int = 0
    early_leave_minutes: int = 0
    is_late: bool = False
    is_early_leave: bool = False
    status: str = "absent"
    calculated_at: str | None = None


class MonthSummaryOut(BaseModel):
    year_month: str
    from_: str = Field(alias="from")
    to: str
    days_recorded: int = 0
    complete_days: int = 0
    late_days: int = 0
    early_leave_days: int = 0
    work_minutes: int = 0
    late_minutes: int = 0
    early_leave_minutes: int = 0

    model_config = {"populate_by_name": True}


class SummaryOut(BaseModel):
    today: DailyOut
    month: MonthSummaryOut


class TodayOut(BaseModel):
    work_day: str | None = None
    owner_id: str | None = None
    check_in: str | None = None
    check_out: str | None = None
    check_in_status: str | None = None
    check_out_status: str | None = None
    check_in_source: str | None = None
    check_out_source: str | None = None
    is_late: bool = False
    is_early_leave: bool = False
    late_minutes: int = 0
    early_leave_minutes: int = 0
    work_minutes: int | None = None
    status: str = "absent"
    shift_id: str | None = None
    shift_code: str | None = None
    shift_name: str | None = None
    rules: AttendanceSettingsOut | None = None
    demo: bool = False


class PunchResultOut(BaseModel):
    ok: bool
    reason_code: str = ""
    message: str = ""
    record_id: str | None = None
    type: str | None = None
    punched_at: str | None = None
    distance_m: float | None = None
    face_score: float | None = None
    threshold: float | None = None
    site_id: str | None = None
    is_late: bool = False
    is_early_leave: bool = False
    time_status: str = ""
    late_minutes: int = 0
    early_leave_minutes: int = 0
    shift_id: str | None = None
    shift_code: str | None = None
    shift_name: str | None = None
    daily_status: str | None = None


class UserShiftDefaultOut(BaseModel):
    id: str
    owner_id: str
    shift_id: str
    effective_from: str
    shift_code: str | None = None
    shift_name: str | None = None
    phone: str | None = None  # 若能从部门成员反查则返回
    is_current: bool = True  # True=今日已生效；False=仅有未来排期
    as_of: str | None = None  # 列表判定「当前」所用日期


class UserShiftDefaultIn(BaseModel):
    shift_id: str
    effective_from: str | None = None
    owner_id: str | None = None  # admin 可为他人指定
    phone: str | None = None  # 推荐：11 位手机号，优先于 owner_id


class UserShiftDefaultClearOut(BaseModel):
    owner_id: str
    deleted: int
    phone: str | None = None


class RecordOut(BaseModel):
    id: str
    owner_id: str
    punch_type: str
    punched_at: str | None = None
    lat: float
    lng: float
    distance_m: float
    site_id: str | None = None
    face_score: float | None = None
    liveness_ok: bool = True
    is_late: bool = False
    is_early_leave: bool = False
    time_status: str = "on_time"
    shift_id: str | None = None
    client: str = ""
    device_info: dict[str, Any] = Field(default_factory=dict)


class EventOut(BaseModel):
    id: str
    owner_id: str
    event_type: str
    punch_type: str = ""
    lat: float | None = None
    lng: float | None = None
    distance_m: float | None = None
    face_score: float | None = None
    threshold: float | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    device_info: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


class AuditOut(BaseModel):
    id: str
    owner_id: str
    action: str
    outcome: str
    reason_code: str = ""
    reason_message: str = ""
    geo_distance_m: float | None = None
    face_score: float | None = None
    threshold: float | None = None
    request_id: str = ""
    created_at: str | None = None


class MakeupCreateIn(BaseModel):
    work_day: str = Field(..., description="YYYY-MM-DD")
    punch_type: str = Field("in", description="in|out")
    reason: str = Field(..., min_length=2, description="补卡理由")
    punch_time: str | None = Field(None, description="可选 HH:MM，默认班次正点")


class MakeupReviewIn(BaseModel):
    approve: bool = True
    comment: str = ""


class MakeupOut(BaseModel):
    id: str
    owner_id: str
    work_day: str
    punch_type: str
    requested_at: str | None = None
    reason: str = ""
    status: str
    reviewer_id: str | None = None
    review_comment: str = ""
    reviewed_at: str | None = None
    approval_backend: str = "local"
    created_at: str | None = None
    applied: bool | None = None
    apply_note: str = ""


class AppealCreateIn(BaseModel):
    work_day: str
    reason: str = Field(..., min_length=2)
    event_id: str = ""


class AppealReviewIn(BaseModel):
    approve: bool = True
    comment: str = ""


class AppealOut(BaseModel):
    id: str
    owner_id: str
    work_day: str
    event_id: str | None = None
    reason: str = ""
    status: str
    reviewer_id: str | None = None
    review_comment: str = ""
    reviewed_at: str | None = None
    created_at: str | None = None


class AttendanceSettingsUpdateIn(BaseModel):
    name: str | None = None
    timezone: str | None = None
    workdays: list[int] | None = None
    work_start: str | None = None
    work_end: str | None = None
    late_grace_minutes: int | None = None
    early_leave_grace_minutes: int | None = None
    punch_in_window_start: str | None = None
    punch_in_window_end: str | None = None
    punch_out_window_start: str | None = None
    punch_out_window_end: str | None = None
    max_punch_in_per_day: int | None = None
    max_punch_out_per_day: int | None = None
    enabled: bool | None = None


class ShiftUpdateIn(BaseModel):
    name: str | None = None
    work_start: str | None = None
    work_end: str | None = None
    late_grace_minutes: int | None = None
    early_leave_grace_minutes: int | None = None
    punch_in_window_start: str | None = None
    punch_in_window_end: str | None = None
    punch_out_window_start: str | None = None
    punch_out_window_end: str | None = None
    enabled: bool | None = None


class SiteOut(BaseModel):
    id: str
    name: str
    lat: float
    lng: float
    radius_m: float
    enabled: bool = True
    created_at: str | None = None


class SiteCreateIn(BaseModel):
    name: str = "办公地点"
    lat: float
    lng: float
    radius_m: float = 500.0
    enabled: bool = True


class SiteUpdateIn(BaseModel):
    name: str | None = None
    lat: float | None = None
    lng: float | None = None
    radius_m: float | None = None
    enabled: bool | None = None
