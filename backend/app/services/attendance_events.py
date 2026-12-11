"""考勤事件类型枚举：打卡路径写入与 Agent 失败问答共用。"""

from __future__ import annotations

FACE_FAIL = "FACE_FAIL"
GPS_FAIL = "GPS_FAIL"
OUTSIDE_WINDOW = "OUTSIDE_WINDOW"
NOT_WORKDAY = "NOT_WORKDAY"
LATE = "LATE"
EARLY_LEAVE = "EARLY_LEAVE"
CLOCK_IN = "CLOCK_IN"
CLOCK_OUT = "CLOCK_OUT"
QUALITY_FAIL = "QUALITY_FAIL"
NOT_ENROLLED = "NOT_ENROLLED"
RULES_DISABLED = "RULES_DISABLED"
DUPLICATE = "DUPLICATE"
OTHER = "OTHER"

# 旧 reason_code → 规范 event_type
REASON_TO_EVENT: dict[str, str] = {
    "face_mismatch": FACE_FAIL,
    "quality_fail": QUALITY_FAIL,
    "no_face": QUALITY_FAIL,
    "multi_face": QUALITY_FAIL,
    "not_enrolled": NOT_ENROLLED,
    "geo_out_of_range": GPS_FAIL,
    "missing_location": GPS_FAIL,
    "outside_punch_window": OUTSIDE_WINDOW,
    "not_workday": NOT_WORKDAY,
    "rules_disabled": RULES_DISABLED,
    "rules_invalid": RULES_DISABLED,
    "already_punched": DUPLICATE,
    "duplicate": DUPLICATE,
}


def event_type_for_reason(reason_code: str | None, *, punch_type: str = "") -> str:
    code = (reason_code or "").strip()
    if code in REASON_TO_EVENT:
        return REASON_TO_EVENT[code]
    pt = (punch_type or "").strip().lower()
    if code in {"ok", "success", ""} and pt == "in":
        return CLOCK_IN
    if code in {"ok", "success", ""} and pt == "out":
        return CLOCK_OUT
    return OTHER


def success_event_type(punch_type: str) -> str:
    return CLOCK_IN if (punch_type or "").strip().lower() == "in" else CLOCK_OUT
