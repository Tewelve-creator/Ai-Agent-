"""移动端待审提醒总线（轮询收件箱；正式环境可换成企微/站内信）。"""

from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow import Workflow, WorkflowRun


_DEMO_WF_ID = "wf_demo_mobile_push"
_BUS: list[dict[str, Any]] = []
_RESULT_BUS: list[dict[str, Any]] = []
_LOCK = Lock()
_BUS_MAX = 40
_RESULT_MAX = 40


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    from app.core.timefmt import to_iso_utc, utcnow

    return to_iso_utc(dt or utcnow()) or ""


def _push_bus_add(item: dict[str, Any]) -> None:
    with _LOCK:
        _BUS.insert(0, item)
        del _BUS[_BUS_MAX:]


def enqueue_human_review_notice(
    *,
    target_owner_id: str,
    task_id: str,
    workflow_id: str,
    subject: str = "",
    preview: str = "",
    from_owner_id: str = "",
    title: str = "工作流待审",
) -> dict[str, Any] | None:
    """流程到达人工审核时写入手机收件箱；同 task 未读不重复塞。"""
    target = (target_owner_id or "").strip()
    tid = (task_id or "").strip()
    if not target or not tid:
        return None

    body = (subject or "").strip() or "有一条流程等待人工审核"
    prev = (preview or "").replace("\n", " ").strip()[:80]

    with _LOCK:
        for item in _BUS:
            if (
                item.get("target_owner_id") == target
                and item.get("task_id") == tid
                and item.get("unread")
                and item.get("kind") == "human_review"
            ):
                item["body"] = body
                item["preview"] = prev
                item["at"] = _iso()
                return dict(item)

    notice = {
        "id": f"push_{uuid4().hex[:10]}",
        "task_id": tid,
        "workflow_id": (workflow_id or "").strip(),
        "target_owner_id": target,
        "from_owner_id": (from_owner_id or target).strip(),
        "title": title,
        "body": body,
        "preview": prev,
        "at": _iso(),
        "unread": True,
        "kind": "human_review",
    }
    _push_bus_add(notice)
    return notice


def enqueue_review_reminder(
    *,
    target_owner_id: str,
    task_id: str,
    workflow_id: str,
    subject: str = "",
    preview: str = "",
    from_owner_id: str = "",
) -> dict[str, Any] | None:
    """流程到达人工审核时写入移动端提醒（同账号收件箱；不改 run 归属）。

    同一 task_id 未读提醒去重，避免重复落库/轮询刷屏。
    """
    target = (target_owner_id or "").strip()
    tid = (task_id or "").strip()
    if not target or not tid:
        return None

    with _LOCK:
        for item in _BUS:
            if (
                item.get("target_owner_id") == target
                and item.get("task_id") == tid
                and item.get("unread")
                and item.get("kind") == "human_review"
            ):
                return dict(item)

    body = (subject or "").strip() or "有一条工作流待人工审核"
    notice = {
        "id": f"push_{uuid4().hex[:10]}",
        "task_id": tid,
        "workflow_id": (workflow_id or "").strip(),
        "target_owner_id": target,
        "from_owner_id": (from_owner_id or target).strip(),
        "title": "待人工审核",
        "body": body,
        "preview": (preview or "").replace("\n", " ").strip()[:80],
        "at": _iso(),
        "unread": True,
        "kind": "human_review",
    }
    _push_bus_add(notice)
    return notice


def _result_bus_add(item: dict[str, Any]) -> None:
    with _LOCK:
        _RESULT_BUS.insert(0, item)
        del _RESULT_BUS[_RESULT_MAX:]


def list_push_inbox(owner_id: str, *, unread_only: bool = True) -> list[dict[str, Any]]:
    with _LOCK:
        items = [dict(x) for x in _BUS if x.get("target_owner_id") == owner_id]
    if unread_only:
        items = [x for x in items if x.get("unread")]
    return items


def ack_push(owner_id: str, push_id: str) -> bool:
    with _LOCK:
        for item in _BUS:
            if item.get("id") == push_id and item.get("target_owner_id") == owner_id:
                item["unread"] = False
                return True
    return False


def list_review_results(owner_id: str, *, unread_only: bool = True) -> list[dict[str, Any]]:
    """PC 待审台：手机/异端审完后的回传结果。"""
    with _LOCK:
        items = [dict(x) for x in _RESULT_BUS if x.get("target_owner_id") == owner_id]
    if unread_only:
        items = [x for x in items if x.get("unread")]
    return items


def ack_review_result(owner_id: str, result_id: str) -> bool:
    with _LOCK:
        for item in _RESULT_BUS:
            if item.get("id") == result_id and item.get("target_owner_id") == owner_id:
                item["unread"] = False
                return True
    return False


def record_review_result(
    *,
    target_owner_id: str,
    task_id: str,
    workflow_id: str,
    decision: str,
    reviewer: str = "",
    run_status: str = "",
    title: str = "",
    subject: str = "",
    comment: str = "",
    source: str = "mobile",
) -> dict[str, Any] | None:
    """审完写一条给 PC 发起方看的回传。"""
    target = (target_owner_id or "").strip()
    if not target:
        return None
    decision_norm = (decision or "").strip().lower()
    if decision_norm in {"approve", "approved", "通过", "pass"}:
        decision_norm = "approve"
        decision_label = "通过"
    elif decision_norm in {"reject", "rejected", "驳回", "deny"}:
        decision_norm = "reject"
        decision_label = "驳回"
    else:
        decision_label = decision_norm or "已处理"

    notice = {
        "id": f"rr_{uuid4().hex[:10]}",
        "task_id": task_id,
        "workflow_id": workflow_id,
        "target_owner_id": target,
        "decision": decision_norm,
        "decision_label": decision_label,
        "reviewer": (reviewer or "")[:40],
        "run_status": run_status or "",
        "title": (title or "工作流待审")[:80],
        "subject": (subject or "")[:120],
        "comment": (comment or "")[:200],
        "source": source,
        "at": _iso(),
        "unread": True,
        "kind": "review_result",
    }
    _result_bus_add(notice)
    return notice


async def simulate_human_review_and_push(
    db: AsyncSession,
    *,
    actor_owner_id: str,
    target_owner_id: str | None = None,
    email_subject: str = "",
    draft: str = "",
) -> dict[str, Any]:
    """创建一条 waiting_human 运行，并写入移动端推送收件箱。"""
    target = (target_owner_id or actor_owner_id).strip() or actor_owner_id
    subject = (email_subject or "").strip() or "客户询价邮件 · 请审核回复草稿"
    body = (draft or "").strip() or (
        "李婷您好：\n\n"
        "关于贵司 30 席标准版询价，初步口径如下：\n"
        "1）30 席适用约 88 折；\n"
        "2）签署后约 5～10 个工作日开通；\n"
        "3）华东实施排期需评估后确认，暂不承诺本月内上线。\n\n"
        "请领导审阅后通过或驳回。"
    )

    wf = await db.get(Workflow, _DEMO_WF_ID)
    if wf is None:
        wf = Workflow(
            id=_DEMO_WF_ID,
            owner_id=actor_owner_id,
            name="邮件智能处理（答辩演示）",
            description="Demo：跑到人工审核节点后模拟推送移动端",
            nodes=[
                {"id": "n_start", "type": "start", "name": "开始"},
                {"id": "n_email", "type": "email_agent", "name": "邮件理解"},
                {"id": "n_human", "type": "human_review", "name": "人工审核"},
                {"id": "n_end", "type": "end", "name": "结束"},
            ],
            edges=[
                {"source": "n_start", "target": "n_email"},
                {"source": "n_email", "target": "n_human"},
                {"source": "n_human", "target": "n_end"},
            ],
            status="published",
            extra={"demo": True},
        )
        db.add(wf)
        await db.flush()

    task_id = f"task_push_{uuid4().hex[:10]}"
    now = _utcnow()
    pending = {
        "node_id": "n_human",
        "draft": body,
        "email_subject": subject,
        "require_reason": True,
        "demo_push": True,
    }
    run = WorkflowRun(
        id=f"wfr_{uuid4().hex[:12]}",
        workflow_id=_DEMO_WF_ID,
        owner_id=target,
        name="邮件智能处理（答辩演示）",
        task_id=task_id,
        status="waiting_human",
        nodes=list(wf.nodes or []),
        edges=list(wf.edges or []),
        paused_node_id="n_human",
        context={
            "owner_id": target,
            "pc_notify_owner_id": actor_owner_id,
            "draft": body,
            "pending_review": pending,
            "demo_push": True,
        },
        logs=[
            {"time": _iso(now), "level": "info", "message": "PC 触发工作流演示运行"},
            {"time": _iso(now), "level": "info", "message": "邮件 Agent 已生成回复草稿"},
            {
                "time": _iso(now),
                "level": "warn",
                "message": "到达人工审核节点，已模拟推送移动端",
            },
        ],
        started_at=now,
        result_snapshot={"status": "waiting_human", "pending_review": pending},
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    notice = enqueue_human_review_notice(
        target_owner_id=target,
        task_id=task_id,
        workflow_id=_DEMO_WF_ID,
        subject=subject,
        preview=body,
        from_owner_id=actor_owner_id,
    )

    return {
        "task_id": task_id,
        "workflow_id": _DEMO_WF_ID,
        "run_id": run.id,
        "target_owner_id": target,
        "push": notice,
        "tips": [
            "已写入待审提醒收件箱（小程序轮询，非微信系统推送）",
            "请用同一账号打开小程序「待审」查看角标与列表",
        ],
    }


async def notify_existing_pending_to_mobile(
    db: AsyncSession,
    *,
    actor_owner_id: str,
    task_id: str,
    target_owner_id: str | None = None,
) -> dict[str, Any]:
    """已有 waiting_human 任务时，仅写入推送收件箱。"""
    result = await db.execute(select(WorkflowRun).where(WorkflowRun.task_id == task_id))
    run = result.scalar_one_or_none()
    if run is None or run.status != "waiting_human":
        raise ValueError("待审任务不存在或状态不是 waiting_human")

    # 仅当显式指定 target_owner_id 时才改归属；空则只推送、不挪 run
    explicit_target = (target_owner_id or "").strip()
    target = explicit_target or (run.owner_id or actor_owner_id).strip()
    ctx = dict(run.context or {})
    # 记住 PC 发起方：推手机后 PC 仍可取回审核；手机审完后回传
    if not str(ctx.get("pc_notify_owner_id") or "").strip():
        ctx["pc_notify_owner_id"] = actor_owner_id
    if explicit_target and run.owner_id != explicit_target:
        run.owner_id = explicit_target
        ctx["owner_id"] = explicit_target
        # 改归属时强制保留发起方，避免被后续逻辑冲掉
        ctx["pc_notify_owner_id"] = actor_owner_id
    run.context = ctx
    await db.commit()
    await db.refresh(run)

    ctx = run.context if isinstance(run.context, dict) else {}
    pending = ctx.get("pending_review") if isinstance(ctx.get("pending_review"), dict) else {}
    subject = str(pending.get("email_subject") or run.name or "待审任务")
    draft = str(pending.get("draft") or ctx.get("draft") or "")

    notice = enqueue_human_review_notice(
        target_owner_id=target,
        task_id=run.task_id,
        workflow_id=run.workflow_id,
        subject=subject,
        preview=draft,
        from_owner_id=actor_owner_id,
    )
    return {"task_id": run.task_id, "push": notice, "target_owner_id": target}
