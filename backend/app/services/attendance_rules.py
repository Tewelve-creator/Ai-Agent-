"""考勤规则工具：时区、窗口、班次字段合并、迟到/早退分钟。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

SHIFT_STANDARD_ID = "00000000-0000-4000-8000-000000000021"
SHIFT_EARLY_ID = "00000000-0000-4000-8000-000000000022"
SHIFT_LATE_ID = "00000000-0000-4000-8000-000000000023"

DEFAULT_SETTINGS: dict[str, Any] = {
    "id": "00000000-0000-4000-8000-000000000010",
    "name": "默认考勤规则",
    "timezone": "Asia/Shanghai",
    "workdays": [1, 2, 3, 4, 5],
    "work_start": "09:00",
    "work_end": "18:00",
    "late_grace_minutes": 0,
    "early_leave_grace_minutes": 0,
    "punch_in_window_start": "06:00",
    "punch_in_window_end": "12:00",
    "punch_out_window_start": "16:00",
    "punch_out_window_end": "23:59",
    "max_punch_in_per_day": 1,
    "max_punch_out_per_day": 1,
    "enabled": True,
}


def parse_work_day(value: str | None) -> str:
    """校验并返回 YYYY-MM-DD；非法则抛 ValueError。"""
    raw = (value or "").strip()
    if not raw:
        raise ValueError("invalid_date")
    try:
        return datetime.strptime(raw[:10], "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise ValueError("invalid_date") from exc


def parse_team_roster_day(value: str | None, *, timezone_name: str = "Asia/Shanghai", max_lookback_days: int = 90) -> str:
    """团队今日查询日：默认今天；不可未来；不可早于 lookback。"""
    tz = ZoneInfo(timezone_name or "Asia/Shanghai")
    today = datetime.now(timezone.utc).astimezone(tz).date().isoformat()
    if value is None or not str(value).strip():
        return today
    day = parse_work_day(value)
    if day > today:
        raise ValueError("date_in_future")
    earliest = (datetime.strptime(today, "%Y-%m-%d").date() - timedelta(days=max_lookback_days)).isoformat()
    if day < earliest:
        raise ValueError("date_out_of_range")
    return day


def parse_year_month(value: str | None) -> str | None:
    """校验 YYYY-MM；空则 None；非法 ValueError。"""
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.strptime(raw[:7], "%Y-%m")
    except ValueError as exc:
        raise ValueError("invalid_month") from exc
    return f"{dt.year:04d}-{dt.month:02d}"


def parse_hhmm(value: str) -> time:
    """解析 HH:MM[:SS]；非法则 ValueError('invalid_time')。"""
    raw = (value or "").strip() or "00:00"
    parts = raw.split(":")
    try:
        h = int(parts[0]) if parts and parts[0] != "" else 0
        m = int(parts[1]) if len(parts) > 1 and parts[1] != "" else 0
        s = int(parts[2]) if len(parts) > 2 and parts[2] != "" else 0
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid_time") from exc
    if not (0 <= h <= 23 and 0 <= m <= 59 and 0 <= s <= 59):
        raise ValueError("invalid_time")
    return time(hour=h, minute=m, second=s)


def parse_hhmm_safe(value: str | None, fallback: str = "00:00") -> time:
    try:
        return parse_hhmm(value if value is not None else fallback)
    except ValueError:
        try:
            return parse_hhmm(fallback)
        except ValueError:
            return time(0, 0, 0)


def parse_workdays(raw: Any) -> set[int]:
    """工作日集合；非法项跳过，全非法则回退周一～五。"""
    out: set[int] = set()
    for x in raw or []:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= 7:
            out.add(n)
    return out or {1, 2, 3, 4, 5}


def normalize_timezone(name: str | None) -> str:
    """统一为中国标准时间（北京时间）的 IANA 标识。

    北京无独立 IANA 区名，标准写法为 Asia/Shanghai（与 CST / PRC 同属 UTC+8）。
    """
    raw = (name or "").strip()
    if not raw:
        return "Asia/Shanghai"
    key = raw.replace(" ", "").lower()
    aliases = {
        "asia/shanghai": "Asia/Shanghai",
        "asia/beijing": "Asia/Shanghai",
        "asia/chongqing": "Asia/Shanghai",
        "asia/harbin": "Asia/Shanghai",
        "prc": "Asia/Shanghai",
        "cst": "Asia/Shanghai",
        "cst-8": "Asia/Shanghai",
        "utc+8": "Asia/Shanghai",
        "utc+08:00": "Asia/Shanghai",
        "+08:00": "Asia/Shanghai",
        "beijing": "Asia/Shanghai",
        "北京": "Asia/Shanghai",
        "北京时间": "Asia/Shanghai",
        "中国标准时间": "Asia/Shanghai",
    }
    if key in aliases:
        return aliases[key]
    try:
        ZoneInfo(raw)
        return raw
    except Exception:  # noqa: BLE001
        return "Asia/Shanghai"


def resolve_tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(normalize_timezone(name))
    except Exception:  # noqa: BLE001
        return ZoneInfo("Asia/Shanghai")


def to_local(now: datetime, tz_name: str) -> datetime:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(resolve_tz(tz_name))


def punch_day_for(now: datetime, tz_name: str) -> str:
    return to_local(now, tz_name).date().isoformat()


def _minutes_of_day(t: time) -> int:
    return t.hour * 60 + t.minute


def in_window(local_now: datetime, start_hhmm: str, end_hhmm: str) -> bool:
    cur = local_now.hour * 60 + local_now.minute
    start = _minutes_of_day(parse_hhmm_safe(start_hhmm, "00:00"))
    end = _minutes_of_day(parse_hhmm_safe(end_hhmm, "23:59"))
    if start <= end:
        return start <= cur <= end
    return cur >= start or cur <= end


@dataclass
class RuleEval:
    ok: bool
    reason_code: str = ""
    message: str = ""
    is_late: bool = False
    is_early_leave: bool = False
    late_minutes: int = 0
    early_leave_minutes: int = 0
    time_status: str = "on_time"
    punch_day: str = ""
    local_time: str = ""
    shift_id: str = ""


def settings_to_dict(row: Any | None) -> dict[str, Any]:
    if row is None:
        return dict(DEFAULT_SETTINGS)
    return {
        "id": row.id,
        "name": row.name,
        "timezone": row.timezone,
        "workdays": list(row.workdays or [1, 2, 3, 4, 5]),
        "work_start": row.work_start,
        "work_end": row.work_end,
        "late_grace_minutes": int(row.late_grace_minutes or 0),
        "early_leave_grace_minutes": int(row.early_leave_grace_minutes or 0),
        "punch_in_window_start": row.punch_in_window_start,
        "punch_in_window_end": row.punch_in_window_end,
        "punch_out_window_start": row.punch_out_window_start,
        "punch_out_window_end": row.punch_out_window_end,
        "max_punch_in_per_day": int(row.max_punch_in_per_day or 1),
        "max_punch_out_per_day": int(row.max_punch_out_per_day or 1),
        "enabled": bool(row.enabled),
    }


def shift_to_dict(row: Any | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "work_start": row.work_start,
        "work_end": row.work_end,
        "late_grace_minutes": int(row.late_grace_minutes or 0),
        "early_leave_grace_minutes": int(row.early_leave_grace_minutes or 0),
        "punch_in_window_start": row.punch_in_window_start,
        "punch_in_window_end": row.punch_in_window_end,
        "punch_out_window_start": row.punch_out_window_start,
        "punch_out_window_end": row.punch_out_window_end,
        "enabled": bool(row.enabled),
    }


def merge_org_and_shift(org: dict[str, Any], shift: dict[str, Any]) -> dict[str, Any]:
    """组织 settings（工作日/次数/时区）+ 班次（正点/窗口/宽限）。"""
    out = dict(org)
    for key in (
        "work_start",
        "work_end",
        "late_grace_minutes",
        "early_leave_grace_minutes",
        "punch_in_window_start",
        "punch_in_window_end",
        "punch_out_window_start",
        "punch_out_window_end",
    ):
        if key in shift and shift[key] is not None:
            out[key] = shift[key]
    out["shift_id"] = shift.get("id") or ""
    out["shift_code"] = shift.get("code") or ""
    out["shift_name"] = shift.get("name") or ""
    return out


def late_minutes_for(check_in_local: datetime, shift: dict[str, Any]) -> int:
    work_start = parse_hhmm_safe(shift.get("work_start") or "09:00", "09:00")
    grace = max(0, int(shift.get("late_grace_minutes") or 0))
    deadline = datetime.combine(check_in_local.date(), work_start, tzinfo=check_in_local.tzinfo) + timedelta(
        minutes=grace
    )
    delta = check_in_local - deadline
    return max(0, int(delta.total_seconds() // 60))


def early_leave_minutes_for(check_out_local: datetime, shift: dict[str, Any]) -> int:
    work_end = parse_hhmm_safe(shift.get("work_end") or "18:00", "18:00")
    grace = max(0, int(shift.get("early_leave_grace_minutes") or 0))
    earliest = datetime.combine(check_out_local.date(), work_end, tzinfo=check_out_local.tzinfo) - timedelta(
        minutes=grace
    )
    delta = earliest - check_out_local
    return max(0, int(delta.total_seconds() // 60))


def evaluate_punch_rules(
    *,
    org: dict[str, Any],
    shift: dict[str, Any],
    punch_type: str,
    now: datetime,
) -> RuleEval:
    """打卡前：工作日 + 窗口；并给出本次可能的迟到/早退分钟。"""
    try:
        settings = merge_org_and_shift(org, shift)
        tz = settings.get("timezone") or "Asia/Shanghai"
        local = to_local(now, tz)
        day = local.date().isoformat()
        local_s = local.strftime("%H:%M:%S")
        punch_type = "out" if punch_type == "out" else "in"
        shift_id = str(shift.get("id") or "")

        if not org.get("enabled", True):
            return RuleEval(
                False, "rules_disabled", "考勤规则未启用", punch_day=day, local_time=local_s, shift_id=shift_id
            )

        workdays = parse_workdays(org.get("workdays"))
        if local.isoweekday() not in workdays:
            return RuleEval(
                False,
                "not_workday",
                "今日非工作日，无需打卡",
                punch_day=day,
                local_time=local_s,
                shift_id=shift_id,
            )

        if punch_type == "in":
            w0 = settings.get("punch_in_window_start") or "06:00"
            w1 = settings.get("punch_in_window_end") or "12:00"
            # 窗口字段非法时拒绝打卡，避免静默用错误窗口放行
            try:
                parse_hhmm(w0)
                parse_hhmm(w1)
            except ValueError:
                return RuleEval(
                    False,
                    "rules_invalid",
                    "班次上班窗口配置无效",
                    punch_day=day,
                    local_time=local_s,
                    shift_id=shift_id,
                )
            if not in_window(local, w0, w1):
                return RuleEval(
                    False,
                    "outside_punch_window",
                    f"不在上班打卡窗口（{w0}～{w1}）",
                    punch_day=day,
                    local_time=local_s,
                    shift_id=shift_id,
                )
            late_m = late_minutes_for(local, settings)
            return RuleEval(
                True,
                "",
                "",
                is_late=late_m > 0,
                late_minutes=late_m,
                time_status="late" if late_m > 0 else "on_time",
                punch_day=day,
                local_time=local_s,
                shift_id=shift_id,
            )

        w0 = settings.get("punch_out_window_start") or "16:00"
        w1 = settings.get("punch_out_window_end") or "23:59"
        try:
            parse_hhmm(w0)
            parse_hhmm(w1)
        except ValueError:
            return RuleEval(
                False,
                "rules_invalid",
                "班次下班窗口配置无效",
                punch_day=day,
                local_time=local_s,
                shift_id=shift_id,
            )
        if not in_window(local, w0, w1):
            return RuleEval(
                False,
                "outside_punch_window",
                f"不在下班打卡窗口（{w0}～{w1}）",
                punch_day=day,
                local_time=local_s,
                shift_id=shift_id,
            )
        early_m = early_leave_minutes_for(local, settings)
        return RuleEval(
            True,
            "",
            "",
            is_early_leave=early_m > 0,
            early_leave_minutes=early_m,
            time_status="early_leave" if early_m > 0 else "on_time",
            punch_day=day,
            local_time=local_s,
            shift_id=shift_id,
        )
    except ValueError:
        local = to_local(now, (org or {}).get("timezone") or "Asia/Shanghai")
        return RuleEval(
            False,
            "rules_invalid",
            "考勤规则配置无效",
            punch_day=local.date().isoformat(),
            local_time=local.strftime("%H:%M:%S"),
            shift_id=str((shift or {}).get("id") or ""),
        )
