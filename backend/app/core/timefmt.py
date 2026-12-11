"""统一时间序列化：库内按 UTC 存（常无 tzinfo），对外输出带 Z，展示用东八区。"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

CN_TZ = ZoneInfo("Asia/Shanghai")


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        # SQLite / 历史数据：naive 一律视为 UTC
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_iso_utc(dt: datetime | None) -> str | None:
    """API 字段：2026-09-07T12:00:00Z，前端 Date 可正确解析。"""
    if dt is None:
        return None
    return ensure_utc(dt).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_dt(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value)
    raw = str(value).strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw.replace(" ", "T"))
    except ValueError:
        return None
    return ensure_utc(dt)


def to_cn_label(value: datetime | str | None, fmt: str = "%m-%d %H:%M") -> str:
    """短标签：按北京时间。"""
    dt = parse_dt(value)
    if dt is None:
        return ""
    return dt.astimezone(CN_TZ).strftime(fmt)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
