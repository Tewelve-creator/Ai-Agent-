"""工作流 run 持久化：DB 为主，替代 JSON 文件待审缓存。"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timefmt import to_iso_utc, utcnow
from app.models.workflow import Workflow, WorkflowRun

logger = logging.getLogger("app.workflow.run")


def _utcnow() -> datetime:
    return utcnow()


async def ensure_workflow_record(
    db: AsyncSession,
    *,
    workflow_id: str,
    name: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    owner_id: str,
) -> Workflow:
    row = await db.get(Workflow, workflow_id)
    if row is None:
        row = Workflow(
            id=workflow_id,
            owner_id=owner_id,
            name=name or "未命名流程",
            nodes=nodes,
            edges=edges,
            status="draft",
        )
        db.add(row)
    else:
        row.name = name or row.name
        row.nodes = nodes
        row.edges = edges
        if not row.owner_id:
            row.owner_id = owner_id
    await db.flush()
    return row


async def create_run_record(
    db: AsyncSession,
    *,
    workflow_id: str,
    name: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    owner_id: str,
    task_id: str,
) -> WorkflowRun:
    await ensure_workflow_record(
        db,
        workflow_id=workflow_id,
        name=name,
        nodes=nodes,
        edges=edges,
        owner_id=owner_id,
    )
    run = WorkflowRun(
        id=f"wfr_{uuid4().hex[:12]}",
        workflow_id=workflow_id,
        owner_id=owner_id,
        name=name,
        task_id=task_id,
        status="running",
        nodes=nodes,
        edges=edges,
        logs=[],
        context={},
        started_at=_utcnow(),
    )
    db.add(run)
    await db.flush()
    logger.info(
        "workflow run started",
        extra={
            "run_id": run.id,
            "task_id": task_id,
            "workflow_id": workflow_id,
            "owner_id": owner_id,
        },
    )
    return run


async def finalize_run_record(
    db: AsyncSession,
    *,
    task_id: str,
    status: str,
    logs: list[dict[str, Any]],
    context: dict[str, Any],
    result_snapshot: dict[str, Any],
    paused_node_id: str | None = None,
) -> WorkflowRun | None:
    result = await db.execute(select(WorkflowRun).where(WorkflowRun.task_id == task_id))
    run = result.scalar_one_or_none()
    if run is None:
        logger.warning("finalize_run_record: task_id=%s not found", task_id)
        return None

    run.status = status
    run.logs = logs
    run.context = context
    run.result_snapshot = result_snapshot
    run.paused_node_id = paused_node_id
    if status in ("success", "failed", "waiting_human"):
        run.finished_at = _utcnow() if status != "waiting_human" else None
    await db.flush()

    logger.info(
        "workflow run finalized",
        extra={
            "run_id": run.id,
            "task_id": task_id,
            "workflow_id": run.workflow_id,
            "status": status,
            "log_count": len(logs),
        },
    )
    return run


def _pc_notify_owner_id(run: WorkflowRun) -> str:
    ctx = run.context if isinstance(run.context, dict) else {}
    return str(ctx.get("pc_notify_owner_id") or "").strip()


def _reviewer_owner_id(run: WorkflowRun) -> str:
    ctx = run.context if isinstance(run.context, dict) else {}
    return str(ctx.get("reviewer_owner_id") or "").strip()


def _mobile_notify_ids(run: WorkflowRun) -> set[str]:
    ctx = run.context if isinstance(run.context, dict) else {}
    raw = ctx.get("mobile_notify_owner_ids")
    ids: set[str] = set()
    if isinstance(raw, list):
        for x in raw:
            s = str(x or "").strip()
            if s:
                ids.add(s)
    return ids


def _caller_can_review(run: WorkflowRun, owner_id: str | None) -> bool:
    """归属人、PC 发起方、指定审核人、或演示端同步名单均可审。"""
    if not owner_id:
        return True
    if not run.owner_id or run.owner_id == owner_id:
        return True
    if _pc_notify_owner_id(run) == owner_id:
        return True
    if _reviewer_owner_id(run) == owner_id:
        return True
    return owner_id in _mobile_notify_ids(run)


async def _caller_linked_via_dispatch(
    db: AsyncSession, *, task_id: str, owner_id: str
) -> bool:
    """交办事单的派发人 / 经办人可观测同一条 workflow run。"""
    from app.models.workflow import TaskDispatch

    rows = await db.scalars(
        select(TaskDispatch)
        .where(TaskDispatch.workflow_run_task_id == task_id)
        .limit(40)
    )
    oid = (owner_id or "").strip()
    if not oid:
        return False
    for row in rows.all():
        if row.dispatcher_id == oid:
            return True
        if (row.assignee_owner_id or "") in ("", oid):
            return True
    return False


def _reclaim_run_to_caller(run: WorkflowRun, owner_id: str) -> None:
    """审核人/发起方办理时：把 context.owner_id 对齐到办理人，便于读写草稿。
    注意：邮件草稿仍可能在 PC 发起方名下；resume 路径会用 ctx.owner_id。
    若办理人不是草稿 owner，应保留 pc_notify 的 owner 用于邮件 API。
    """
    ctx = dict(run.context or {})
    pc = str(ctx.get("pc_notify_owner_id") or "").strip()
    # 邮件草稿在 PC 发起方：办理时 context.owner_id 保持 PC，避免手机号读不到草稿
    mail_owner = pc or run.owner_id or owner_id
    ctx["owner_id"] = mail_owner
    # 不强制改 run.owner_id 为办理人，避免 PC 待审列表丢失；认领时仅写 decision
    run.context = ctx


async def get_pending_run_db(
    db: AsyncSession,
    task_id: str,
    *,
    owner_id: str | None = None,
) -> WorkflowRun | None:
    result = await db.execute(select(WorkflowRun).where(WorkflowRun.task_id == task_id))
    run = result.scalar_one_or_none()
    if run is None or run.status != "waiting_human":
        return None
    if _caller_can_review(run, owner_id):
        return run
    if owner_id and await _caller_linked_via_dispatch(db, task_id=task_id, owner_id=owner_id):
        return run
    return None


async def list_pending_reviews(
    db: AsyncSession,
    *,
    owner_id: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """跨工作流列出当前用户可见的 waiting_human（含指定审核人/演示同步）。"""
    limit = min(max(limit, 1), 50)
    # 多取再过滤：演示场景下审核人未必是 run.owner_id
    rows = await db.scalars(
        select(WorkflowRun)
        .where(WorkflowRun.status == "waiting_human")
        .order_by(WorkflowRun.created_at.desc())
        .limit(min(limit * 5, 100))
    )
    items: list[dict[str, Any]] = []
    for run in rows.all():
        if not _caller_can_review(run, owner_id):
            continue
        ctx = run.context if isinstance(run.context, dict) else {}
        pending = ctx.get("pending_review") if isinstance(ctx.get("pending_review"), dict) else {}
        items.append(
            {
                "run_id": run.id,
                "task_id": run.task_id,
                "workflow_id": run.workflow_id,
                "name": run.name,
                "status": run.status,
                "paused_node_id": run.paused_node_id or pending.get("node_id"),
                "draft": pending.get("draft") or ctx.get("draft") or "",
                "email_id": pending.get("email_id") or ctx.get("email_id"),
                "email_subject": pending.get("email_subject"),
                "draft_email_id": pending.get("draft_email_id") or ctx.get("draft_email_id"),
                "require_reason": bool(pending.get("require_reason", True)),
                "started_at": to_iso_utc(run.started_at),
                "created_at": to_iso_utc(run.created_at),
            }
        )
        if len(items) >= limit:
            break
    return items


def pending_run_to_dict(run: WorkflowRun) -> dict[str, Any]:
    return {
        "task_id": run.task_id,
        "workflow_id": run.workflow_id,
        "name": run.name,
        "nodes": list(run.nodes or []),
        "edges": list(run.edges or []),
        "context": dict(run.context or {}),
        "logs": list(run.logs or []),
        "paused_node_id": run.paused_node_id,
    }


_API_HINTS = (
    ("/email/", "email"),
    ("/rag/", "rag"),
    ("/excel/", "excel"),
    ("/ppt/", "ppt"),
    ("POST /email", "email"),
    ("POST /rag", "rag"),
    ("POST /excel", "excel"),
    ("extract", "email"),
    ("reply", "email"),
    ("rag_search", "rag"),
    ("insight", "excel"),
)


def _infer_api_calls(logs: list[Any]) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for item in logs:
        if not isinstance(item, dict):
            continue
        msg = str(item.get("message") or "")
        module = None
        for hint, name in _API_HINTS:
            if hint.lower() in msg.lower():
                module = name
                break
        if module is None and ("调度" in msg or "POST" in msg or "调用" in msg):
            module = "orchestrator"
        if module is None:
            continue
        calls.append(
            {
                "time": item.get("time"),
                "module": module,
                "level": item.get("level") or "info",
                "message": msg[:180],
                "node_id": item.get("node_id"),
                "node_type": item.get("node_type"),
            }
        )
    return calls[-30:]


def _node_label(node: dict[str, Any]) -> str:
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    return str(data.get("label") or node.get("label") or node.get("id") or "节点")


def _node_type(node: dict[str, Any]) -> str:
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    return str(data.get("nodeType") or data.get("type") or node.get("type") or "unknown")


def build_observe_snapshot(run: WorkflowRun) -> dict[str, Any]:
    """移动编排观测台：从 WorkflowRun 推导节点态 / Superstep / 模块调用探针。"""
    nodes = list(run.nodes or [])
    logs = list(run.logs or []) if isinstance(run.logs, list) else []
    ctx = run.context if isinstance(run.context, dict) else {}
    pending = ctx.get("pending_review") if isinstance(ctx.get("pending_review"), dict) else {}
    paused = run.paused_node_id or pending.get("node_id")

    status_by_id: dict[str, str] = {}
    order: list[str] = []
    for item in logs:
        if not isinstance(item, dict):
            continue
        nid = item.get("node_id")
        if not nid:
            continue
        nid = str(nid)
        if nid not in status_by_id:
            order.append(nid)
        level = str(item.get("level") or "info")
        if level == "error":
            status_by_id[nid] = "failed"
        elif level in {"success", "warning"} and status_by_id.get(nid) != "failed":
            # warning 常出现在 human_review 暂停
            if "等待" in str(item.get("message") or "") or run.status == "waiting_human":
                if nid == paused or "人工审核" in str(item.get("message") or ""):
                    status_by_id[nid] = "waiting_human"
                else:
                    status_by_id[nid] = "success"
            else:
                status_by_id[nid] = "success"
        elif status_by_id.get(nid) not in {"failed", "success", "waiting_human"}:
            status_by_id[nid] = "running"

    if run.status == "waiting_human" and paused:
        status_by_id[str(paused)] = "waiting_human"
    if run.status == "running":
        # 最后一个出现的节点若未终态，标为 running
        for nid in reversed(order):
            if status_by_id.get(nid) == "running":
                break
            if status_by_id.get(nid) not in {"failed", "success", "waiting_human"}:
                status_by_id[nid] = "running"
                break

    pipeline: list[dict[str, Any]] = []
    for idx, node in enumerate(nodes):
        nid = str(node.get("id") or f"n{idx}")
        ntype = _node_type(node)
        st = status_by_id.get(nid)
        if st is None:
            if run.status in {"success", "failed"} and nid in order:
                st = "success" if run.status == "success" else "failed"
            elif nid in order:
                st = "running"
            else:
                st = "idle"
        pipeline.append(
            {
                "superstep": idx + 1,
                "node_id": nid,
                "node_type": ntype,
                "label": _node_label(node),
                "status": st,
                "is_current": bool(paused and nid == str(paused))
                or (st == "running" and run.status == "running"),
            }
        )

    current = next((p for p in pipeline if p["is_current"]), None)
    if current is None and pipeline:
        # 取最后一个非 idle
        for p in reversed(pipeline):
            if p["status"] != "idle":
                current = p
                break

    api_calls = _infer_api_calls(logs)
    return {
        "run_id": run.id,
        "task_id": run.task_id,
        "workflow_id": run.workflow_id,
        "name": run.name,
        "status": run.status,
        "review_decision": run.review_decision,
        "paused_node_id": paused,
        "current_superstep": current["superstep"] if current else None,
        "current_node": current,
        "pipeline": pipeline,
        "log_count": len(logs),
        "logs": logs[-80:],
        "api_calls": api_calls,
        "probe": {
            "kind": "workflow_run_observer",
            "source": "WorkflowRun.logs + nodes",
            "poll_hint_ms": 1500,
        },
        "draft_email_id": pending.get("draft_email_id") or ctx.get("draft_email_id"),
        "started_at": to_iso_utc(run.started_at),
        "finished_at": to_iso_utc(run.finished_at),
        "created_at": to_iso_utc(run.created_at),
    }


async def list_recent_runs(
    db: AsyncSession,
    *,
    owner_id: str,
    limit: int = 20,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """跨工作流最近执行（观测台列表）。"""
    limit = min(max(limit, 1), 50)
    filters = [WorkflowRun.owner_id == owner_id]
    if status:
        filters.append(WorkflowRun.status == status)
    rows = await db.scalars(
        select(WorkflowRun)
        .where(*filters)
        .order_by(WorkflowRun.created_at.desc())
        .limit(limit)
    )
    items: list[dict[str, Any]] = []
    for run in rows.all():
        logs = run.logs if isinstance(run.logs, list) else []
        items.append(
            {
                "run_id": run.id,
                "task_id": run.task_id,
                "workflow_id": run.workflow_id,
                "name": run.name,
                "status": run.status,
                "paused_node_id": run.paused_node_id,
                "log_count": len(logs),
                "started_at": to_iso_utc(run.started_at),
                "finished_at": to_iso_utc(run.finished_at),
                "created_at": to_iso_utc(run.created_at),
            }
        )
    return items


async def claim_review_decision(
    db: AsyncSession,
    *,
    task_id: str,
    decision: str,
    owner_id: str | None = None,
) -> tuple[str, WorkflowRun | None]:
    """幂等领取审核：waiting_human → reviewing；已审核则返回 cached。"""
    result = await db.execute(select(WorkflowRun).where(WorkflowRun.task_id == task_id))
    run = result.scalar_one_or_none()
    if run is None:
        return "not_found", None
    if not _caller_can_review(run, owner_id):
        return "forbidden", None
    # 对齐邮件 context.owner_id（保留 PC 草稿归属），不把 run 改挂到手机演示号
    if owner_id:
        _reclaim_run_to_caller(run, owner_id)
        await db.flush()

    if run.review_decision:
        return "already_reviewed", run

    if run.status != "waiting_human":
        if run.result_snapshot:
            return "already_reviewed", run
        return "not_pending", run

    claim_values: dict[str, Any] = {"review_decision": decision, "status": "running"}
    stmt = (
        update(WorkflowRun)
        .where(
            WorkflowRun.id == run.id,
            WorkflowRun.status == "waiting_human",
            WorkflowRun.review_decision.is_(None),
        )
        .values(**claim_values)
    )
    updated = await db.execute(stmt)
    await db.flush()
    if updated.rowcount == 0:
        await db.refresh(run)
        if run.review_decision or run.result_snapshot:
            return "already_reviewed", run
        return "conflict", run

    await db.refresh(run)
    logger.info(
        "workflow review claimed",
        extra={"task_id": task_id, "decision": decision, "run_id": run.id},
    )
    return "claimed", run


async def list_workflow_runs(
    db: AsyncSession,
    *,
    workflow_id: str,
    owner_id: str,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    offset = (page - 1) * page_size

    filters = (
        WorkflowRun.workflow_id == workflow_id,
        WorkflowRun.owner_id == owner_id,
    )
    total = await db.scalar(select(func.count()).select_from(WorkflowRun).where(*filters)) or 0
    rows = await db.scalars(
        select(WorkflowRun)
        .where(*filters)
        .order_by(WorkflowRun.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )
    items = []
    for run in rows.all():
        logs = run.logs if isinstance(run.logs, list) else []
        items.append(
            {
                "run_id": run.id,
                "task_id": run.task_id,
                "workflow_id": run.workflow_id,
                "name": run.name,
                "status": run.status,
                "review_decision": run.review_decision,
                "log_count": len(logs),
                "started_at": to_iso_utc(run.started_at),
                "finished_at": to_iso_utc(run.finished_at),
                "created_at": to_iso_utc(run.created_at),
            }
        )

    success_count = await db.scalar(
        select(func.count())
        .select_from(WorkflowRun)
        .where(
            WorkflowRun.workflow_id == workflow_id,
            WorkflowRun.owner_id == owner_id,
            WorkflowRun.status == "success",
        )
    ) or 0
    total_runs = await db.scalar(
        select(func.count())
        .select_from(WorkflowRun)
        .where(WorkflowRun.workflow_id == workflow_id, WorkflowRun.owner_id == owner_id)
    ) or 0

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "stats": {
            "total_runs": total_runs,
            "success_runs": success_count,
            "success_rate": round(success_count / total_runs, 4) if total_runs else 0.0,
        },
    }


async def get_run_detail(
    db: AsyncSession,
    *,
    task_id: str,
    owner_id: str,
) -> WorkflowRun | None:
    result = await db.execute(select(WorkflowRun).where(WorkflowRun.task_id == task_id))
    run = result.scalar_one_or_none()
    if run is None:
        return None
    if _caller_can_review(run, owner_id):
        return run
    if await _caller_linked_via_dispatch(db, task_id=task_id, owner_id=owner_id):
        return run
    return None
