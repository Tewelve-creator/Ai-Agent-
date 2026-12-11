"""日程 Agent：空闲时段扫描（Python）+ 推荐解释（LLM/规则）。"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.schemas.common import TaskResult
from app.services.llm_client import acomplete_json, llm_configured

# 与前端 toLocalISO（本地墙钟、无偏移）对齐；中国用户默认东八区
APP_TZ = ZoneInfo("Asia/Shanghai")


def _task_id(prefix: str = "calendar") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _as_local(dt: datetime) -> datetime:
    """无时区按东八区墙钟理解；有时区则转到东八区。"""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=APP_TZ)
    return dt.astimezone(APP_TZ)


def _wall_iso(dt: datetime) -> str:
    """输出本地墙钟 ISO（无 Z/偏移），避免前端再 +8 小时。"""
    return _as_local(dt).strftime("%Y-%m-%dT%H:%M:%S")


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _as_local(value)
    if value is None:
        return None
    raw = str(value).strip().replace("Z", "+00:00")
    try:
        return _as_local(datetime.fromisoformat(raw))
    except ValueError:
        return None


def find_free_slots(
    *,
    events: list[dict[str, Any]],
    day: datetime,
    duration_minutes: int = 60,
    work_start_hour: int = 9,
    work_end_hour: int = 18,
    max_slots: int = 5,
    step_minutes: int | None = None,
) -> list[dict[str, Any]]:
    """确定性空闲时段搜索（Python，不依赖 LLM）。按时区本地工作日 9–18 扫描。"""
    day = _as_local(day)
    day_start = day.replace(hour=work_start_hour, minute=0, second=0, microsecond=0)
    day_end = day.replace(hour=work_end_hour, minute=0, second=0, microsecond=0)
    duration = timedelta(minutes=max(duration_minutes, 15))
    step = timedelta(minutes=max(step_minutes or 30, 15))

    busy: list[tuple[datetime, datetime]] = []
    for e in events:
        s, e_end = _as_local(e["start_at"]), _as_local(e["end_at"])
        if e_end <= day_start or s >= day_end:
            continue
        busy.append((max(s, day_start), min(e_end, day_end)))
    busy.sort(key=lambda x: x[0])

    merged: list[tuple[datetime, datetime]] = []
    for s, e_end in busy:
        if not merged or s > merged[-1][1]:
            merged.append((s, e_end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e_end))

    slots: list[dict[str, Any]] = []
    cursor = day_start
    for s, e_end in merged + [(day_end, day_end)]:
        while cursor + duration <= s:
            score = 0.9 if 10 <= cursor.hour < 12 or 14 <= cursor.hour < 16 else 0.75
            if cursor.hour == 12:
                score = 0.45
            slots.append(
                {
                    "start_at": _wall_iso(cursor),
                    "end_at": _wall_iso(cursor + duration),
                    "score": score,
                    "reason": "工作时段空闲，冲突风险低",
                }
            )
            if len(slots) >= max_slots:
                return slots
            cursor += step
        cursor = max(cursor, e_end)
    return slots


def _merge_llm_ranking(
    base_slots: list[dict[str, Any]], ranked: list[Any], limit: int = 5
) -> list[dict[str, Any]]:
    """只允许 LLM 调整分数/理由/顺序，时段以 Python 扫描结果为准，避免说明与卡片不一致。"""
    by_start = {str(s["start_at"]): dict(s) for s in base_slots}
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in ranked:
        if not isinstance(item, dict):
            continue
        start = str(item.get("start_at") or "")
        # 兼容 LLM 带上 +00:00 / Z 的写法
        parsed = _parse_dt(start)
        key = _wall_iso(parsed) if parsed else start
        base = by_start.get(key) or by_start.get(start[:19])
        if not base:
            continue
        row = dict(base)
        if item.get("score") is not None:
            try:
                row["score"] = float(item["score"])
            except (TypeError, ValueError):
                pass
        if item.get("reason"):
            row["reason"] = str(item["reason"])
        merged.append(row)
        seen.add(str(row["start_at"]))
    for s in sorted(base_slots, key=lambda x: -float(x.get("score") or 0)):
        if str(s["start_at"]) not in seen:
            merged.append(s)
    return merged[: max(1, limit)]


async def suggest_slots(
    *,
    events: list[dict[str, Any]],
    day: datetime,
    duration_minutes: int = 60,
    title_hint: str = "",
    max_slots: int = 8,
    reschedule: bool = False,
) -> TaskResult:
    # 重排需要互不重叠的整段空档，步进=时长；普通推荐可用 30 分钟滑动窗
    step = duration_minutes if reschedule else 30
    slots = find_free_slots(
        events=events,
        day=day,
        duration_minutes=duration_minutes,
        max_slots=max_slots,
        step_minutes=step,
    )
    slots.sort(key=lambda s: -float(s.get("score") or 0))
    mode = "heuristic"
    local_day = _as_local(day).strftime("%Y-%m-%d")
    explanation = (
        f"已扫描 {local_day} 工作时段（09:00–18:00），"
        f"找到 {len(slots)} 个可用 {duration_minutes} 分钟空档。"
    )
    # 重排场景跳过 LLM：避免 30–60s 超时，并保证返回足够多互不重叠时段
    if slots and llm_configured() and not reschedule:
        data = await acomplete_json(
            "你是日程助手。候选时段的 start_at/end_at 已是本地时间（东八区墙钟），"
            "请按评分降序排序并简要解释。"
            "输出 JSON："
            '{"ranked":[{"start_at":"...","end_at":"...","score":0-1,"reason":"..."}],'
            '"explanation":"..."}。'
            "explanation 中提到的钟点必须与 ranked 完全一致，禁止改写或换算时区。",
            f"会议主题提示: {title_hint}\n候选(本地时间): {slots}",
        )
        if data and isinstance(data.get("ranked"), list) and data["ranked"]:
            slots = _merge_llm_ranking(slots, data["ranked"], limit=min(5, max_slots))
            explanation = str(data.get("explanation") or explanation)
            mode = "llm"
    elif reschedule and slots:
        explanation = (
            f"已为 {local_day} 生成 {len(slots)} 个互不重叠推荐时段，"
            "可一键将当日日程重排到这些空档。"
        )
        mode = "reschedule"

    if not slots:
        explanation = "当天工作时段已排满，建议换日或缩短会议时长。"

    return TaskResult(
        task_id=_task_id("suggest"),
        agent="calendar_agent",
        status="success",
        output={
            "slots": slots,
            "day": local_day,
            "duration_minutes": duration_minutes,
            "explanation": explanation,
            "mode": mode,
        },
        next_action="可选用推荐时段创建日程",
    )


async def ai_create_from_text(*, text: str, base_day: datetime | None = None) -> TaskResult:
    """自然语言创建日程：LLM 优先，失败则规则解析。"""
    base = _as_local(base_day or datetime.now(APP_TZ))
    mode = "llm" if llm_configured() else "heuristic"
    parsed: dict[str, Any] | None = None
    if mode == "llm":
        data = await acomplete_json(
            "从中文自然语言解析会议。时间一律按东八区本地墙钟理解。"
            '输出 JSON：{"title":"...","start_at":"YYYY-MM-DDTHH:mm:ss","end_at":"YYYY-MM-DDTHH:mm:ss",'
            '"location":"...","participants":"...","confidence":0-1}。'
            "start_at/end_at 不要带 Z 或时区偏移。",
            f"基准日(本地): {_wall_iso(base)}\n用户输入: {text}",
        )
        if data and data.get("title") and data.get("start_at") and data.get("end_at"):
            start = _parse_dt(data["start_at"])
            end = _parse_dt(data["end_at"])
            if start and end:
                parsed = {
                    **data,
                    "start_at": _wall_iso(start),
                    "end_at": _wall_iso(end),
                }

    if not parsed:
        mode = "heuristic"
        parsed = _heuristic_parse_nlp(text, base)

    return TaskResult(
        task_id=_task_id("ai_create"),
        agent="calendar_agent",
        status="success",
        output={"draft": parsed, "mode": mode, "raw_text": text},
        next_action="人工确认后调用创建日程接口",
    )


def _heuristic_parse_nlp(text: str, base: datetime) -> dict[str, Any]:
    day = _as_local(base)
    if "明天" in text:
        day = day + timedelta(days=1)
    elif "后天" in text:
        day = day + timedelta(days=2)

    hour, minute = 14, 0
    m = re.search(r"(\d{1,2})(?::|：|点)(\d{1,2})?", text)
    if m:
        hour = min(int(m.group(1)), 23)
        minute = int(m.group(2) or 0)
    elif "上午" in text:
        hour = 10
    elif "下午" in text:
        hour = 15
    elif "晚上" in text:
        hour = 19

    start = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
    end = start + timedelta(hours=1)

    title = "会议"
    m2 = re.search(r"和(.+?)(?:开会|见面|沟通|讨论)", text)
    if m2:
        title = f"与{m2.group(1).strip()}会议"
    elif "评审" in text:
        title = "技术方案评审"
    elif "演示" in text:
        title = "产品演示会议"
    else:
        cleaned = re.sub(r"(明天|后天|今天|上午|下午|晚上|\d{1,2}(?::|：|点)\d{0,2})", "", text)
        cleaned = cleaned.strip(" ，,。")
        if cleaned:
            title = cleaned[:40]

    participants = ""
    if m2:
        participants = m2.group(1).strip()

    return {
        "title": title,
        "start_at": _wall_iso(start),
        "end_at": _wall_iso(end),
        "location": "线上会议室" if "线上" in text else "",
        "participants": participants,
        "confidence": 0.7,
    }
