"""企业智能记忆：把分散在办公模块的上下文聚合为可追溯的个人工作记忆。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_owner_id, require_perm
from app.db.session import get_db
from app.models.assistant import Task
from app.models.calendar import CalendarEvent, CalendarVideoSession
from app.models.email import Email
from app.models.oa import OAFlow
from app.models.rag import Document

router = APIRouter(dependencies=[Depends(require_perm("home:view"))])

SOURCE_META = {
    "task": {"label": "任务", "path": "/assistant", "color": "blue"},
    "email": {"label": "邮件", "path": "/email", "color": "gold"},
    "calendar": {"label": "日程", "path": "/calendar", "color": "cyan"},
    "meeting": {"label": "会议", "path": "/calendar", "color": "purple"},
    "approval": {"label": "审批", "path": "/oa", "color": "orange"},
    "knowledge": {"label": "知识", "path": "/rag", "color": "green"},
}


def _time(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone().strftime("%m-%d %H:%M")


def _contains(query: str, *values: str) -> bool:
    if not query:
        return True
    text = " ".join(str(v or "") for v in values).lower()
    return query.lower() in text


@router.get("/overview")
async def memory_overview(
    query: str = Query("", max_length=100),
    limit: int = Query(30, ge=10, le=80),
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """返回当前用户的工作足迹；每一条均保留来源模块和原始入口。"""
    search = query.strip()
    records: list[dict[str, Any]] = []

    tasks = (await db.execute(
        select(Task).where(Task.owner_id == owner_id).order_by(Task.created_at.desc()).limit(limit)
    )).scalars().all()
    for row in tasks:
        if _contains(search, row.text, row.owner, row.team, row.due):
            records.append({
                "id": f"task-{row.id}", "source": "task", "title": row.text,
                "summary": f"负责人：{row.owner or '待分配'} · 截止：{row.due or '待定'}",
                "time": _time(row.created_at), "status": "已完成" if row.done else "待跟进",
                "path": "/assistant",
            })

    emails = (await db.execute(
        select(Email).where(Email.owner_id == owner_id).order_by(Email.received_at.desc()).limit(limit)
    )).scalars().all()
    for row in emails:
        if _contains(search, row.subject, row.sender, row.snippet, row.body):
            records.append({
                "id": f"email-{row.id}", "source": "email", "title": row.subject,
                "summary": (row.snippet or row.body or "邮件暂无摘要")[:180],
                "time": _time(row.received_at), "status": "未读" if row.status == "unread" else "已读",
                "path": "/email",
            })

    events = (await db.execute(
        select(CalendarEvent).where(CalendarEvent.owner_id == owner_id)
        .order_by(CalendarEvent.start_at.desc()).limit(limit)
    )).scalars().all()
    for row in events:
        if _contains(search, row.title, row.description, row.location, row.participants):
            records.append({
                "id": f"calendar-{row.id}", "source": "calendar", "title": row.title,
                "summary": (row.description or "无日程说明")[:180], "time": _time(row.start_at),
                "status": "日程", "path": "/calendar",
            })

    meetings = (await db.execute(
        select(CalendarVideoSession).where(CalendarVideoSession.owner_id == owner_id)
        .order_by(CalendarVideoSession.started_at.desc()).limit(limit)
    )).scalars().all()
    for row in meetings:
        if _contains(search, row.title, row.room_name):
            minutes = max(1, round((row.duration_seconds or 0) / 60))
            records.append({
                "id": f"meeting-{row.id}", "source": "meeting", "title": row.title or "视频会议",
                "summary": f"会议号：{row.room_name or '—'} · 时长约 {minutes} 分钟",
                "time": _time(row.started_at), "status": "已结束", "path": "/calendar",
            })

    flows = (await db.execute(
        select(OAFlow).where(OAFlow.owner_id == owner_id).order_by(OAFlow.updated_at.desc()).limit(limit)
    )).scalars().all()
    for row in flows:
        if _contains(search, row.title, row.content, row.flow_no, row.current_node):
            status = {"pending": "待审批", "approved": "已通过", "rejected": "已驳回", "draft": "草稿"}.get(row.status, row.status)
            records.append({
                "id": f"approval-{row.id}", "source": "approval", "title": row.title,
                "summary": f"{row.flow_no} · 当前节点：{row.current_node or '—'}",
                "time": _time(row.updated_at or row.submitted_at), "status": status, "path": "/oa",
            })

    documents = (await db.execute(
        select(Document).where(Document.owner_id == owner_id).order_by(Document.created_at.desc()).limit(limit)
    )).scalars().all()
    for row in documents:
        if _contains(search, row.filename, row.mime_type):
            records.append({
                "id": f"knowledge-{row.id}", "source": "knowledge", "title": row.filename,
                "summary": f"知识文档 · {row.chunk_count or 0} 个检索片段",
                "time": _time(row.created_at), "status": {"ready": "可检索", "processing": "处理中", "queued": "等待处理", "failed": "处理失败"}.get(row.status, row.status),
                "path": "/rag",
            })

    records.sort(key=lambda item: item["time"], reverse=True)
    records = records[:limit]
    counts = {key: 0 for key in SOURCE_META}
    for item in records:
        counts[item["source"]] += 1
    pending = sum(1 for item in records if item["status"] in {"待跟进", "待审批", "未读"})
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "items": records,
            "counts": counts,
            "pending_count": pending,
            "source_meta": SOURCE_META,
            "insight": f"已汇入 {len(records)} 条工作上下文，其中 {pending} 条关联待办可前往“统一待办”处理；此处仅用于回溯上下文。",
        },
    }
