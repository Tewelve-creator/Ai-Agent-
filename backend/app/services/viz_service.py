"""数据可视化：跨模块指标聚合 + 自定义看板持久化。"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.assistant import Conversation, Message, Task
from app.models.browser import BrowserRun
from app.models.rag_log import RagQueryLog
from app.services import rag_service
from app.services.cache_helper import _get_redis

_CST = timezone(timedelta(hours=8))
_DASHBOARD_PREFIX = "viz:dashboards:"
_MEMORY_DASHBOARDS: dict[str, list[dict[str, Any]]] = {}


def _day_bucket(db: AsyncSession, column: Any):
    dialect = getattr(getattr(db, "bind", None), "dialect", None)
    if getattr(dialect, "name", "") == "sqlite":
        return func.strftime("%Y-%m-%d", column)
    return func.date_trunc("day", column)


def _day_key(value: Any) -> str:
    return value[:10] if isinstance(value, str) else value.date().isoformat()

DEFAULT_WIDGETS = [
    {"id": "kpi", "type": "kpi", "title": "核心指标", "span": 24},
    {"id": "activity", "type": "activity", "title": "消息活跃趋势", "span": 14, "chart_type": "line"},
    {"id": "module", "type": "module", "title": "模块使用分布", "span": 10, "chart_type": "pie"},
    {"id": "rag", "type": "rag", "title": "知识库文档进度", "span": 12, "chart_type": "bar"},
    {"id": "browser", "type": "browser", "title": "浏览器 Agent 用量", "span": 12, "chart_type": "bar"},
    {"id": "tasks", "type": "tasks", "title": "任务完成率", "span": 24},
]


class DashboardCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    widgets: list[dict[str, Any]] | None = None


class DashboardUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    widgets: list[dict[str, Any]] | None = None


def _range_start(days: int) -> datetime:
    today_start = datetime.now(_CST).replace(hour=0, minute=0, second=0, microsecond=0)
    return today_start - timedelta(days=max(days - 1, 0))


async def get_overview(db: AsyncSession, owner_id: str, days: int = 7) -> dict[str, Any]:
    days = max(1, min(int(days or 7), 90))
    today_start = datetime.now(_CST).replace(hour=0, minute=0, second=0, microsecond=0)
    range_start = _range_start(days)

    msg_period = (
        await db.execute(
            select(func.count(Message.id))
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Conversation.owner_id == owner_id, Message.created_at >= range_start)
        )
    ).scalar() or 0

    task_total = (
        await db.execute(select(func.count(Task.id)).where(Task.owner_id == owner_id))
    ).scalar() or 0
    task_done = (
        await db.execute(
            select(func.count(Task.id)).where(Task.owner_id == owner_id, Task.done.is_(True))
        )
    ).scalar() or 0

    day_rows = (
        await db.execute(
            select(
                _day_bucket(db, Message.created_at).label("day"),
                func.count(Message.id).label("cnt"),
            )
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Conversation.owner_id == owner_id, Message.created_at >= range_start)
            .group_by("day")
            .order_by("day")
        )
    ).all()
    day_map = {_day_key(r[0]): r[1] for r in day_rows}

    task_day_rows = (
        await db.execute(
            select(
                _day_bucket(db, Task.created_at).label("day"),
                func.count(Task.id).label("cnt"),
            )
            .where(Task.owner_id == owner_id, Task.created_at >= range_start)
            .group_by("day")
            .order_by("day")
        )
    ).all()
    task_day_map = {_day_key(r[0]): r[1] for r in task_day_rows}

    activity_trend = []
    for i in range(days - 1, -1, -1):
        d = (today_start - timedelta(days=i)).date()
        activity_trend.append(
            {
                "date": d.strftime("%m-%d"),
                "messages": day_map.get(d.isoformat(), 0),
                "tasks": task_day_map.get(d.isoformat(), 0),
            }
        )

    rag_stats = await rag_service.get_stats(db, owner_id)
    rag_query_count = (
        await db.execute(
            select(func.count()).select_from(RagQueryLog).where(RagQueryLog.owner_id == owner_id)
        )
    ).scalar() or 0

    browser_search = (
        await db.execute(
            select(func.count())
            .select_from(BrowserRun)
            .where(BrowserRun.owner_id == owner_id, BrowserRun.action == "search")
        )
    ).scalar() or 0
    browser_fetch = (
        await db.execute(
            select(func.count())
            .select_from(BrowserRun)
            .where(BrowserRun.owner_id == owner_id, BrowserRun.action == "fetch")
        )
    ).scalar() or 0
    browser_research = (
        await db.execute(
            select(func.count())
            .select_from(BrowserRun)
            .where(BrowserRun.owner_id == owner_id, BrowserRun.action == "research")
        )
    ).scalar() or 0

    module_usage = [
        {"name": "办公助手", "value": int(msg_period)},
        {"name": "知识库 RAG", "value": int(rag_query_count)},
        {"name": "浏览器搜索", "value": int(browser_search)},
        {"name": "浏览器抓取", "value": int(browser_fetch)},
        {"name": "深度研究", "value": int(browser_research)},
        {"name": "任务协作", "value": int(task_total)},
    ]
    module_usage = [x for x in module_usage if x["value"] > 0]
    if not module_usage:
        module_usage = [{"name": "暂无数据", "value": 1}]

    rag_progress = [
        {"name": "已就绪", "value": int(rag_stats.get("ready_documents", 0) or 0)},
        {
            "name": "待处理",
            "value": max(
                int(rag_stats.get("document_count", 0) or 0) - int(rag_stats.get("ready_documents", 0) or 0),
                0,
            ),
        },
    ]

    return {
        "days": days,
        "kpis": [
            {"key": "messages_period", "label": f"{days}日消息", "value": int(msg_period), "unit": "条"},
            {"key": "tasks", "label": "任务总数", "value": int(task_total), "unit": "个"},
            {"key": "tasks_done", "label": "已完成", "value": int(task_done), "unit": "个"},
            {
                "key": "kb_count",
                "label": "知识库",
                "value": int(rag_stats.get("knowledge_base_count", 0) or 0),
                "unit": "个",
            },
            {
                "key": "doc_count",
                "label": "文档数",
                "value": int(rag_stats.get("document_count", 0) or 0),
                "unit": "份",
            },
            {"key": "rag_queries", "label": "RAG 问答", "value": int(rag_query_count), "unit": "次"},
        ],
        "activity_trend": activity_trend,
        "module_usage": module_usage,
        "rag_progress": rag_progress,
        "rag_stats": rag_stats,
        "browser_stats": {
            "search_count": int(browser_search),
            "fetch_count": int(browser_fetch),
            "research_count": int(browser_research),
        },
        "task_completion_rate": round(task_done / task_total * 100, 1) if task_total else 0,
        "default_widgets": DEFAULT_WIDGETS,
    }


def list_data_sources() -> list[dict[str, Any]]:
    return [
        {"id": "assistant", "name": "办公助手消息", "path": "/assistant"},
        {"id": "rag", "name": "知识库 RAG", "path": "/rag"},
        {"id": "browser", "name": "浏览器 Agent", "path": "/browser-agent"},
        {"id": "tasks", "name": "任务协作", "path": "/assistant"},
        {"id": "excel", "name": "Excel / 数据分析", "path": "/data"},
    ]


def _load_dashboards(owner_id: str) -> list[dict[str, Any]]:
    client = _get_redis()
    if client:
        try:
            raw = client.get(_DASHBOARD_PREFIX + owner_id)
            if raw:
                data = json.loads(raw)
                if isinstance(data, list):
                    return data
        except Exception:  # noqa: BLE001
            pass
    return list(_MEMORY_DASHBOARDS.get(owner_id, []))


def _save_dashboards(owner_id: str, items: list[dict[str, Any]]) -> None:
    _MEMORY_DASHBOARDS[owner_id] = items
    client = _get_redis()
    if client:
        try:
            client.setex(
                _DASHBOARD_PREFIX + owner_id,
                86400 * 90,
                json.dumps(items, ensure_ascii=False),
            )
        except Exception:  # noqa: BLE001
            pass


def list_dashboards(owner_id: str) -> list[dict[str, Any]]:
    return _load_dashboards(owner_id)


def create_dashboard(owner_id: str, body: DashboardCreate) -> dict[str, Any]:
    items = _load_dashboards(owner_id)
    now = int(time.time())
    item = {
        "id": str(uuid.uuid4()),
        "name": body.name.strip(),
        "widgets": body.widgets or DEFAULT_WIDGETS,
        "created_at": now,
        "updated_at": now,
    }
    items.insert(0, item)
    _save_dashboards(owner_id, items[:30])
    return item


def update_dashboard(owner_id: str, dashboard_id: str, body: DashboardUpdate) -> dict[str, Any]:
    items = _load_dashboards(owner_id)
    for i, item in enumerate(items):
        if item.get("id") == dashboard_id:
            if body.name is not None:
                item["name"] = body.name.strip()
            if body.widgets is not None:
                item["widgets"] = body.widgets
            item["updated_at"] = int(time.time())
            items[i] = item
            _save_dashboards(owner_id, items)
            return item
    raise ValueError("看板不存在")


def delete_dashboard(owner_id: str, dashboard_id: str) -> None:
    items = _load_dashboards(owner_id)
    next_items = [x for x in items if x.get("id") != dashboard_id]
    if len(next_items) == len(items):
        raise ValueError("看板不存在")
    _save_dashboards(owner_id, next_items)
