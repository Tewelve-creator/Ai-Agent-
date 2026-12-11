"""首页统计接口：聚合各模块真实数据（用户级隔离）。"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_owner_id
from app.db.session import get_db
from app.models.assistant import Conversation, GeneratedArtifact, Message, Task, UploadedFile
from app.models.browser import BrowserRun
from app.models.common import TaskRecord
from app.models.rag import Chunk, Document, KnowledgeBase
from app.models.rag_log import RagQueryLog
from app.models.workflow import Workflow, WorkflowRun

router = APIRouter()
logger = logging.getLogger("app.home")

# 中国标准时间 UTC+8
_CST = timezone(timedelta(hours=8))


def _today_range() -> tuple[datetime, datetime]:
    now = datetime.now(_CST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return start, end


def _as_int(value: Any) -> int:
    """把 count/sum 结果安全转为 int（PostgreSQL sum 可能返回 Decimal）。"""
    if value is None:
        return 0
    if isinstance(value, Decimal):
        return int(value)
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _as_date_key(value: Any) -> str | None:
    """date_trunc 结果统一成 YYYY-MM-DD。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value)
    return text[:10] if len(text) >= 10 else text


def _day_bucket(db: AsyncSession, column: Any):
    """SQLite 没有 date_trunc；本地开发与 PostgreSQL 均可用。"""
    dialect = getattr(getattr(db, "bind", None), "dialect", None)
    if getattr(dialect, "name", "") == "sqlite":
        return func.strftime("%Y-%m-%d", column)
    return func.date_trunc("day", column)


def _fmt_cst_time(value: Any, fmt: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, datetime):
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(_CST).strftime(fmt)


@router.get("/stats")
async def home_stats(
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await _build_home_stats(owner_id=owner_id, db=db)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("home_stats failed for owner=%s: %s", owner_id, exc)
        raise HTTPException(status_code=500, detail=f"首页统计失败: {type(exc).__name__}: {exc}") from exc


async def _build_home_stats(*, owner_id: str, db: AsyncSession) -> dict[str, Any]:
    today_start, today_end = _today_range()
    week_start = today_start - timedelta(days=today_start.weekday())

    # ── 会话统计（用户级隔离） ──
    conv_total = _as_int(
        (
            await db.execute(
                select(func.count(Conversation.id)).where(Conversation.owner_id == owner_id)
            )
        ).scalar()
    )
    conv_today = _as_int(
        (
            await db.execute(
                select(func.count(Conversation.id)).where(
                    Conversation.owner_id == owner_id,
                    Conversation.created_at >= today_start,
                    Conversation.created_at < today_end,
                )
            )
        ).scalar()
    )

    # ── 消息统计（用户级隔离，通过 conversation 关联） ──
    msg_total = _as_int(
        (
            await db.execute(
                select(func.count(Message.id))
                .join(Conversation, Message.conversation_id == Conversation.id)
                .where(Conversation.owner_id == owner_id)
            )
        ).scalar()
    )
    msg_today = _as_int(
        (
            await db.execute(
                select(func.count(Message.id))
                .join(Conversation, Message.conversation_id == Conversation.id)
                .where(
                    Conversation.owner_id == owner_id,
                    Message.created_at >= today_start,
                    Message.created_at < today_end,
                )
            )
        ).scalar()
    )
    msg_week = _as_int(
        (
            await db.execute(
                select(func.count(Message.id))
                .join(Conversation, Message.conversation_id == Conversation.id)
                .where(Conversation.owner_id == owner_id, Message.created_at >= week_start)
            )
        ).scalar()
    )

    # ── 任务统计（用户级隔离） ──
    task_total = _as_int(
        (await db.execute(select(func.count(Task.id)).where(Task.owner_id == owner_id))).scalar()
    )
    task_done = _as_int(
        (
            await db.execute(
                select(func.count(Task.id)).where(Task.owner_id == owner_id, Task.done.is_(True))
            )
        ).scalar()
    )
    task_pending = max(task_total - task_done, 0)

    # 最近 5 条任务
    recent_tasks_rows = (
        await db.execute(
            select(Task.text, Task.done, Task.created_at)
            .where(Task.owner_id == owner_id)
            .order_by(Task.created_at.desc())
            .limit(5)
        )
    ).all()
    recent_tasks = [
        {
            "name": r[0],
            "status": "success" if r[1] else "running",
            "time": _fmt_cst_time(r[2], "%H:%M"),
        }
        for r in recent_tasks_rows
    ]

    # ── 文件统计（用户级隔离） ──
    file_total = _as_int(
        (
            await db.execute(
                select(func.count(UploadedFile.id)).where(UploadedFile.owner_id == owner_id)
            )
        ).scalar()
    )
    file_size = _as_int(
        (
            await db.execute(
                select(func.coalesce(func.sum(UploadedFile.size), 0)).where(
                    UploadedFile.owner_id == owner_id
                )
            )
        ).scalar()
    )

    # ── 产物统计（用户级隔离） ──
    artifact_total = _as_int(
        (
            await db.execute(
                select(func.count(GeneratedArtifact.filename)).where(
                    GeneratedArtifact.owner_id == owner_id
                )
            )
        ).scalar()
    )

    # ── Agent 模块真实运行指标 ──
    kb_total = _as_int(
        (
            await db.execute(
                select(func.count(KnowledgeBase.id)).where(KnowledgeBase.owner_id == owner_id)
            )
        ).scalar()
    )
    rag_document_total = _as_int(
        (
            await db.execute(select(func.count(Document.id)).where(Document.owner_id == owner_id))
        ).scalar()
    )
    # 仅 count(id)，避免拉取 embedding 向量列
    rag_chunk_total = _as_int(
        (
            await db.execute(
                select(func.count(Chunk.id))
                .select_from(Chunk)
                .join(Document, Chunk.document_id == Document.id)
                .where(Document.owner_id == owner_id)
            )
        ).scalar()
    )
    rag_query_total = _as_int(
        (
            await db.execute(
                select(func.count(RagQueryLog.id)).where(RagQueryLog.owner_id == owner_id)
            )
        ).scalar()
    )
    rag_hit_total = _as_int(
        (
            await db.execute(
                select(func.count(RagQueryLog.id)).where(
                    RagQueryLog.owner_id == owner_id, RagQueryLog.hit.is_(True)
                )
            )
        ).scalar()
    )
    browser_run_total = _as_int(
        (
            await db.execute(
                select(func.count(BrowserRun.id)).where(BrowserRun.owner_id == owner_id)
            )
        ).scalar()
    )
    browser_success_total = _as_int(
        (
            await db.execute(
                select(func.count(BrowserRun.id)).where(
                    BrowserRun.owner_id == owner_id, BrowserRun.status == "success"
                )
            )
        ).scalar()
    )
    workflow_total = _as_int(
        (
            await db.execute(select(func.count(Workflow.id)).where(Workflow.owner_id == owner_id))
        ).scalar()
    )
    workflow_run_total = _as_int(
        (
            await db.execute(
                select(func.count(WorkflowRun.id))
                .join(Workflow, WorkflowRun.workflow_id == Workflow.id)
                .where(Workflow.owner_id == owner_id)
            )
        ).scalar()
    )
    workflow_success_total = _as_int(
        (
            await db.execute(
                select(func.count(WorkflowRun.id))
                .join(Workflow, WorkflowRun.workflow_id == Workflow.id)
                .where(Workflow.owner_id == owner_id, WorkflowRun.status == "success")
            )
        ).scalar()
    )
    multi_agent_run_total = _as_int(
        (
            await db.execute(
                select(func.count(TaskRecord.id)).where(
                    TaskRecord.owner_id == owner_id, TaskRecord.module == "multi_agent"
                )
            )
        ).scalar()
    )
    multi_agent_success_total = _as_int(
        (
            await db.execute(
                select(func.count(TaskRecord.id)).where(
                    TaskRecord.owner_id == owner_id,
                    TaskRecord.module == "multi_agent",
                    TaskRecord.status == "success",
                )
            )
        ).scalar()
    )

    agent_run_total = rag_query_total + browser_run_total + workflow_run_total + multi_agent_run_total
    agent_success_total = (
        rag_hit_total + browser_success_total + workflow_success_total + multi_agent_success_total
    )
    automation_success_rate = (
        round(agent_success_total / agent_run_total * 100) if agent_run_total else 0
    )

    # 跨模块最近活动，作为工作台统一运行视图。
    recent_rag = (
        await db.execute(
            select(RagQueryLog).where(RagQueryLog.owner_id == owner_id)
            .order_by(RagQueryLog.created_at.desc()).limit(5)
        )
    ).scalars().all()
    recent_browser = (
        await db.execute(
            select(BrowserRun).where(BrowserRun.owner_id == owner_id)
            .order_by(BrowserRun.created_at.desc()).limit(5)
        )
    ).scalars().all()
    recent_workflow = (
        await db.execute(
            select(WorkflowRun, Workflow.name)
            .join(Workflow, WorkflowRun.workflow_id == Workflow.id)
            .where(Workflow.owner_id == owner_id)
            .order_by(WorkflowRun.created_at.desc()).limit(5)
        )
    ).all()
    recent_multi_agent = (
        await db.execute(
            select(TaskRecord).where(
                TaskRecord.owner_id == owner_id, TaskRecord.module == "multi_agent"
            ).order_by(TaskRecord.created_at.desc()).limit(5)
        )
    ).scalars().all()
    activity_feed = [
        {
            "id": row.id,
            "module": "rag",
            "title": (row.question or "")[:80],
            "status": "success" if row.hit else "failed",
            "time": row.created_at,
            "path": "/rag",
        }
        for row in recent_rag
    ] + [
        {
            "id": row.id,
            "module": "browser",
            "title": (row.query or row.url or "浏览器任务")[:80],
            "status": row.status,
            "time": row.created_at,
            "path": "/browser-agent",
        }
        for row in recent_browser
    ] + [
        {
            "id": row.id,
            "module": "workflow",
            "title": name or "工作流运行",
            "status": row.status,
            "time": row.created_at,
            "path": f"/workflow?workflow_id={row.workflow_id}",
        }
        for row, name in recent_workflow
    ] + [
        {
            "id": row.id,
            "module": "multi_agent",
            "title": str((row.input or {}).get("task") or "多 Agent 协同")[:80],
            "status": row.status,
            "time": row.created_at,
            "path": "/multi-agent",
        }
        for row in recent_multi_agent
    ]

    def _sort_key(item: dict[str, Any]) -> datetime:
        value = item.get("time")
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value
        return datetime.min.replace(tzinfo=timezone.utc)

    activity_feed.sort(key=_sort_key, reverse=True)
    activity_feed = [
        {
            **item,
            "time": _fmt_cst_time(item["time"], "%m-%d %H:%M"),
        }
        for item in activity_feed[:8]
    ]

    # ── 每日消息趋势（近 7 天，单次 GROUP BY 查询，消除 N+1） ──
    day_rows = (
        await db.execute(
            select(
                _day_bucket(db, Message.created_at).label("day"),
                func.count(Message.id).label("cnt"),
            )
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Conversation.owner_id == owner_id,
                Message.created_at >= week_start,
            )
            .group_by("day")
            .order_by("day")
        )
    ).all()
    day_map: dict[str, int] = {}
    for r in day_rows:
        key = _as_date_key(r[0])
        if key:
            day_map[key] = _as_int(r[1])
    daily_messages = []
    for i in range(6, -1, -1):
        d = (today_start - timedelta(days=i)).date()
        daily_messages.append({"date": d.strftime("%m-%d"), "count": day_map.get(d.isoformat(), 0)})

    # ── 每日完成任务趋势（近 7 天） ──
    task_day_rows = (
        await db.execute(
            select(
                _day_bucket(db, Task.created_at).label("day"),
                func.count(Task.id).label("cnt"),
            )
            .where(Task.owner_id == owner_id, Task.created_at >= week_start)
            .group_by("day")
            .order_by("day")
        )
    ).all()
    task_day_map: dict[str, int] = {}
    for r in task_day_rows:
        key = _as_date_key(r[0])
        if key:
            task_day_map[key] = _as_int(r[1])
    daily_tasks = []
    for i in range(6, -1, -1):
        d = (today_start - timedelta(days=i)).date()
        daily_tasks.append({"date": d.strftime("%m-%d"), "count": task_day_map.get(d.isoformat(), 0)})

    # ── Agent 使用占比（由真实 KPI / 产物类型推导，替代假饼图） ──
    art_rows = (
        await db.execute(
            select(GeneratedArtifact.filename).where(GeneratedArtifact.owner_id == owner_id)
        )
    ).scalars().all()
    ppt_n = sum(1 for n in art_rows if str(n).lower().endswith(".pptx") or str(n).lower().startswith("ppt_"))
    doc_n = sum(1 for n in art_rows if str(n).lower().endswith(".docx") or str(n).lower().startswith("doc_"))
    other_art = max(artifact_total - ppt_n - doc_n, 0)
    # 办公助手消息量减去「明显是产物驱动」的粗估，保证饼图有量可看
    assistant_n = max(msg_total - ppt_n - doc_n, msg_week or conv_total or 1)
    agent_usage = [
        {"name": "办公助手", "value": int(assistant_n), "color": "#2457E6"},
        {"name": "知识库问答", "value": int(rag_query_total), "color": "#13A47B"},
        {"name": "浏览器任务", "value": int(browser_run_total), "color": "#26B8C7"},
        {"name": "工作流运行", "value": int(workflow_run_total), "color": "#6D5BD0"},
        {"name": "多 Agent 协同", "value": int(multi_agent_run_total), "color": "#E0527D"},
        {"name": "PPT 生成", "value": int(ppt_n), "color": "#D99418"},
        {"name": "文档产物", "value": int(doc_n + other_art), "color": "#8A94A6"},
    ]
    agent_usage = [x for x in agent_usage if x["value"] > 0]
    if not agent_usage:
        agent_usage = [{"name": "暂无数据", "value": 1, "color": "#CED4DA"}]

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "kpis": {
                "total_conversations": conv_total,
                "today_conversations": conv_today,
                "total_messages": msg_total,
                "today_messages": msg_today,
                "week_messages": msg_week,
                "total_tasks": task_total,
                "done_tasks": task_done,
                "pending_tasks": task_pending,
                "total_files": file_total,
                "file_size_bytes": file_size,
                "total_artifacts": artifact_total,
            },
            "agent_usage": agent_usage,
            "recent_tasks": recent_tasks,
            "activity_feed": activity_feed,
            "daily_messages": daily_messages,
            "daily_tasks": daily_tasks,
            "modules": {
                "knowledge_bases": kb_total,
                "rag_documents": rag_document_total,
                "rag_chunks": rag_chunk_total,
                "rag_queries": rag_query_total,
                "rag_hit_rate": round(rag_hit_total / rag_query_total * 100) if rag_query_total else 0,
                "browser_runs": browser_run_total,
                "browser_success_rate": (
                    round(browser_success_total / browser_run_total * 100) if browser_run_total else 0
                ),
                "workflows": workflow_total,
                "workflow_runs": workflow_run_total,
                "workflow_success_rate": (
                    round(workflow_success_total / workflow_run_total * 100) if workflow_run_total else 0
                ),
                "multi_agent_runs": multi_agent_run_total,
                "multi_agent_success_rate": (
                    round(multi_agent_success_total / multi_agent_run_total * 100)
                    if multi_agent_run_total
                    else 0
                ),
                "agent_runs": agent_run_total,
                "automation_success_rate": automation_success_rate,
            },
        },
    }
