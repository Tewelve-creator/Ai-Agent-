"""日历接口客户端：调用张博洋的日程管理模块，拉取会议列表。

接口规范（待张博洋实现后对接）：
GET /api/v1/calendar/meetings
  ?start_date=2026-08-20
  &end_date=2026-08-20
  &status=completed

返回：
{
  "code": 0,
  "data": [
    {
      "id": "meeting-123",
      "title": "产品迭代周会",
      "start_time": "2026-08-20T14:00:00",
      "end_time": "2026-08-20T15:30:00",
      "participants": ["张伟", "李娜"],
      "content": "会议记录文本...",
      "status": "completed"
    }
  ]
}
"""

import logging
from datetime import date, datetime
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger("services.calendar_client")

CALENDAR_BASE = settings.calendar_api_url or settings.internal_api_base
CALENDAR_TIMEOUT = 15


def _parse_date(value: date | str | None, default: str) -> str:
    """安全解析日期参数：date 对象直接格式化，字符串校验 YYYY-MM-DD 格式，非法值回落默认。"""
    if value is None:
        return default
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        try:
            date.fromisoformat(value)
            return value
        except ValueError:
            logger.warning("日历接口收到非法日期格式: %r，使用默认值 %s", value, default)
            return default
    return default


def format_meetings(meetings: list[dict[str, Any]]) -> str:
    """将会议列表格式化为可注入 LLM context 的文本。"""
    if not meetings:
        return "今日暂无会议安排。"
    lines: list[str] = []
    for m in meetings:
        title = m.get("title") or "未命名会议"
        start = m.get("start_time") or "时间待确认"
        end = m.get("end_time") or ""
        participants = m.get("participants") or []
        content = m.get("content") or "（无会议记录）"
        participants_str = "、".join(participants) if participants else "待确认"
        time_str = f"{start} ~ {end}" if end else start
        lines.append(
            f"【{title}】\n"
            f"时间：{time_str}\n"
            f"参会人员：{participants_str}\n"
            f"会议记录：{content}"
        )
    return "\n\n".join(lines)


async def fetch_meetings(
    owner_id: str,
    ticket: str,
    start_date: date | str | None = None,
    end_date: date | str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """调用日历接口拉取会议列表。

    Args:
        owner_id: 当前用户 ID
        ticket: 服务端签发票据
        start_date: 起始日期（含），默认今天
        end_date: 截止日期（含），默认今天
        status: 会议状态过滤（如 completed / upcoming）

    Returns:
        会议列表，每个会议为 dict（id/title/start_time/end_time/participants/content/status）
    """
    today = date.today().isoformat()
    params: dict[str, str] = {
        "start_date": _parse_date(start_date, today),
        "end_date": _parse_date(end_date, today),
    }
    if status:
        params["status"] = status

    try:
        async with httpx.AsyncClient(timeout=CALENDAR_TIMEOUT) as client:
            resp = await client.get(
                f"{CALENDAR_BASE}/api/v1/calendar/meetings",
                params=params,
                headers={
                    "X-Owner-Id": owner_id,
                    "X-Owner-Ticket": ticket,
                },
            )
            resp.raise_for_status()
            body = resp.json()
            if body.get("code") == 0:
                return body.get("data") or []
            logger.warning("日历接口返回异常 code=%s data_len=%s", body.get("code"), len(body.get("data") or []))
            return []
    except httpx.TimeoutException:
        logger.warning("日历接口超时 (owner=%s)", owner_id)
        return []
    except Exception as exc:
        logger.warning("日历接口调用失败: %s", exc)
        return []
