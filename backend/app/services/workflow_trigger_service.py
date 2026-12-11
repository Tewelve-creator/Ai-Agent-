"""邮件确认后触发工作流（半自动：用户同意再跑）。"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.email import Email
from app.models.workflow import Workflow

# 与前端「智能邮件处理」模板一致，无已存工作流时自动创建
DEFAULT_SMART_EMAIL_NODES: list[dict[str, Any]] = [
    {
        "id": "n1",
        "type": "workflow",
        "position": {"x": 280, "y": 0},
        "data": {
            "label": "新邮件到达",
            "nodeType": "trigger",
            "description": "监听收件箱新邮件事件",
            "config": {"source": "inbox"},
        },
    },
    {
        "id": "n2",
        "type": "workflow",
        "position": {"x": 280, "y": 110},
        "data": {
            "label": "邮件识别",
            "nodeType": "email_recognize",
            "description": "提取主题、正文与附件",
            "config": {"extract_attachments": True},
        },
    },
    {
        "id": "n3",
        "type": "workflow",
        "position": {"x": 280, "y": 220},
        "data": {
            "label": "RAG 检索",
            "nodeType": "rag_search",
            "description": "检索相关知识条目",
            "config": {"top_k": 5, "kb_scope": "default", "score_threshold": 0.6},
        },
    },
    {
        "id": "n4",
        "type": "workflow",
        "position": {"x": 280, "y": 330},
        "data": {
            "label": "AI 生成回复",
            "nodeType": "ai_generate",
            "description": "根据检索结果生成草稿",
            "config": {"tone": "professional"},
        },
    },
    {
        "id": "n5",
        "type": "workflow",
        "position": {"x": 280, "y": 440},
        "data": {
            "label": "人工审核",
            "nodeType": "human_review",
            "description": "人工审核与修改邮件回复内容",
            "config": {
                "timeout_hours": 24,
                "timeout_unit": "hours",
                "require_reason": True,
                "reviewer_mode": "fixed",
                "reviewers": ["张三", "李四"],
                "on_timeout": "reject",
            },
        },
    },
    {
        "id": "n6",
        "type": "workflow",
        "position": {"x": 80, "y": 560},
        "data": {
            "label": "自动发送",
            "nodeType": "auto_send",
            "description": "审核通过后自动发送",
            "config": {},
        },
    },
    {
        "id": "n7",
        "type": "workflow",
        "position": {"x": 480, "y": 560},
        "data": {
            "label": "归档",
            "nodeType": "archive",
            "description": "驳回后归档记录",
            "config": {},
        },
    },
]

DEFAULT_SMART_EMAIL_EDGES: list[dict[str, Any]] = [
    {"id": "e1-2", "source": "n1", "target": "n2"},
    {"id": "e2-3", "source": "n2", "target": "n3"},
    {"id": "e3-4", "source": "n3", "target": "n4"},
    {"id": "e4-5", "source": "n4", "target": "n5"},
    {"id": "e5-6", "source": "n5", "target": "n6", "label": "通过"},
    {"id": "e5-7", "source": "n5", "target": "n7", "label": "驳回"},
]


async def get_owned_email(db: AsyncSession, *, email_id: int, owner_id: str) -> Email | None:
    return await db.scalar(
        select(Email).where(Email.id == email_id, Email.owner_id == owner_id)
    )


def _looks_like_email_workflow(wf: Workflow) -> bool:
    name = (wf.name or "").lower()
    if any(k in name for k in ("邮件", "email", "智能邮件", "询价", "定价")):
        return True
    for node in wf.nodes or []:
        if not isinstance(node, dict):
            continue
        data = node.get("data") if isinstance(node.get("data"), dict) else {}
        ntype = str(data.get("nodeType") or node.get("type") or "")
        if ntype in {"email_recognize", "ai_generate", "human_review", "auto_send"}:
            return True
    return False


async def resolve_trigger_workflow(
    db: AsyncSession,
    *,
    owner_id: str,
    workflow_id: str | None = None,
) -> Workflow:
    """选择要执行的工作流；无可用定义时自动创建「智能邮件处理」。"""
    if workflow_id:
        wf = await db.scalar(
            select(Workflow).where(Workflow.id == workflow_id, Workflow.owner_id == owner_id)
        )
        if wf is None:
            # 兼容无 owner 的历史记录
            wf = await db.scalar(select(Workflow).where(Workflow.id == workflow_id))
            if wf is not None and not (wf.owner_id or "").strip():
                wf.owner_id = owner_id
        if wf is None:
            raise ValueError(f"工作流不存在: {workflow_id}")
        if (wf.owner_id or "").strip() and wf.owner_id != owner_id:
            raise PermissionError("无权访问此工作流")
        return wf

    # 优先 published 邮件类；其次任意邮件类；最后任意最近更新
    rows = (
        await db.execute(
            select(Workflow)
            .where(Workflow.owner_id == owner_id)
            .order_by(Workflow.updated_at.desc())
            .limit(50)
        )
    ).scalars().all()

    published_email = [w for w in rows if w.status == "published" and _looks_like_email_workflow(w)]
    if published_email:
        return published_email[0]

    email_wfs = [w for w in rows if _looks_like_email_workflow(w)]
    if email_wfs:
        return email_wfs[0]

    if rows:
        return rows[0]

    # 自动创建默认智能邮件流程
    wf = Workflow(
        id=f"workflow_{uuid4().hex[:10]}",
        owner_id=owner_id,
        name="智能邮件处理流程",
        description="邮件确认后自动触发：识别 → RAG → AI 草稿 → 人工审核",
        nodes=DEFAULT_SMART_EMAIL_NODES,
        edges=DEFAULT_SMART_EMAIL_EDGES,
        status="published",
    )
    db.add(wf)
    await db.flush()
    return wf
