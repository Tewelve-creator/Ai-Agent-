from __future__ import annotations

"""工作流编排端点。

安全修复（H-01 / H-03）：增加鉴权依赖与限流。
生产化：DB 持久化、审核幂等、执行历史、run_in_threadpool 异步执行。
"""
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.agents.orchestrator.workflow_runner import resume_workflow_review
from app.core.auth import get_owner_id, require_perm
from app.core.rate_limit import check_rate_limit
from app.core.timefmt import to_iso_utc
from app.db.session import get_db
from app.models.common import TaskRecord
from app.models.email import Email
from app.models.workflow import Workflow, WorkflowRun
from app.services.workflow_run_service import (
    build_observe_snapshot,
    claim_review_decision,
    create_run_record,
    finalize_run_record,
    get_pending_run_db,
    get_run_detail,
    list_pending_reviews,
    list_recent_runs,
    list_workflow_runs,
    pending_run_to_dict as db_pending_to_dict,
)
from app.services import mobile_ai_service
from app.services.workflow_trigger_service import get_owned_email, resolve_trigger_workflow

router = APIRouter(dependencies=[Depends(require_perm("agent:workflow"))])


class AiRewriteDraftRequest(BaseModel):
    draft: str = Field("", max_length=8000)
    style: str = Field("concise", description="concise|formal|followup")
    subject: str = ""
    comment: str = ""


class SimulateMobilePushRequest(BaseModel):
    """答辩：模拟 PC 到人审并推到手机。"""

    target_owner_id: str = Field("", description="手机端 owner_id；空则推给当前账号")
    email_subject: str = ""
    draft: str = ""
    task_id: str = Field("", description="若已有待审，只发推送并可改归属到手机账号")


@router.post("/demo/simulate-mobile-push")
async def simulate_mobile_push(
    body: SimulateMobilePushRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """创建/通知一条人审，并写入移动端模拟推送收件箱。"""
    check_rate_limit(owner_id, "workflow:simulate-push")
    from app.services import mobile_push_demo_service as push_svc

    try:
        if (body.task_id or "").strip():
            data = await push_svc.notify_existing_pending_to_mobile(
                db,
                actor_owner_id=owner_id,
                task_id=body.task_id.strip(),
                target_owner_id=(body.target_owner_id or "").strip() or None,
            )
        else:
            data = await push_svc.simulate_human_review_and_push(
                db,
                actor_owner_id=owner_id,
                target_owner_id=(body.target_owner_id or "").strip() or None,
                email_subject=body.email_subject,
                draft=body.draft,
            )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": 0, "message": "ok", "data": data}


@router.get("/demo/push-inbox")
async def list_mobile_push_inbox(
    unread_only: bool = Query(True),
    owner_id: str = Depends(get_owner_id),
):
    from app.services import mobile_push_demo_service as push_svc

    items = push_svc.list_push_inbox(owner_id, unread_only=unread_only)
    return {"code": 0, "message": "ok", "data": {"items": items, "total": len(items)}}


@router.post("/demo/push-inbox/{push_id}/ack")
async def ack_mobile_push(
    push_id: str,
    owner_id: str = Depends(get_owner_id),
):
    from app.services import mobile_push_demo_service as push_svc

    ok = push_svc.ack_push(owner_id, push_id)
    if not ok:
        raise HTTPException(status_code=404, detail="push not found")
    return {"code": 0, "message": "ok", "data": {"acked": True}}


@router.get("/demo/review-results")
async def list_mobile_review_results(
    unread_only: bool = Query(True),
    owner_id: str = Depends(get_owner_id),
):
    """PC 轮询：手机端审完后的回传结果。"""
    from app.services import mobile_push_demo_service as push_svc

    items = push_svc.list_review_results(owner_id, unread_only=unread_only)
    return {"code": 0, "message": "ok", "data": {"items": items, "total": len(items)}}


@router.post("/demo/review-results/{result_id}/ack")
async def ack_mobile_review_result(
    result_id: str,
    owner_id: str = Depends(get_owner_id),
):
    from app.services import mobile_push_demo_service as push_svc

    ok = push_svc.ack_review_result(owner_id, result_id)
    if not ok:
        raise HTTPException(status_code=404, detail="review result not found")
    return {"code": 0, "message": "ok", "data": {"acked": True}}


async def _owner_has_user_data(db: AsyncSession, owner_id: str) -> bool:
    """判断 owner 是否已有邮件/任务等业务数据（真实登录用户）。"""
    email_cnt = await db.scalar(
        select(func.count()).select_from(Email).where(Email.owner_id == owner_id)
    )
    if email_cnt:
        return True
    task_cnt = await db.scalar(
        select(func.count()).select_from(TaskRecord).where(TaskRecord.owner_id == owner_id)
    )
    return bool(task_cnt)


async def _resolve_workflow(
    db: AsyncSession,
    workflow_id: str,
    owner_id: str,
    *,
    allow_claim_orphan: bool = True,
    allow_reclaim_ghost: bool = False,
) -> Workflow | None:
    """按 id+owner 查找；兼容 owner_id 为空的历史工作流（认领给当前用户）。"""
    workflow = await db.scalar(
        select(Workflow).where(Workflow.id == workflow_id, Workflow.owner_id == owner_id)
    )
    if workflow is not None:
        return workflow

    by_id = await db.scalar(select(Workflow).where(Workflow.id == workflow_id))
    if by_id is None:
        return None

    existing_owner = (by_id.owner_id or "").strip()
    if not existing_owner and allow_claim_orphan:
        by_id.owner_id = owner_id
        return by_id
    if existing_owner == owner_id:
        return by_id
    if allow_reclaim_ghost and not await _owner_has_user_data(db, existing_owner):
        by_id.owner_id = owner_id
        return by_id
    raise HTTPException(status_code=403, detail="无权访问此工作流")


class WorkflowDefinition(BaseModel):
    name: str
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)


class SaveWorkflowRequest(WorkflowDefinition):
    workflow_id: str | None = None


class RunWorkflowRequest(BaseModel):
    """允许运行时附带画布定义，避免后端重启后内存丢失。"""

    name: str | None = None
    nodes: list[dict[str, Any]] | None = None
    edges: list[dict[str, Any]] | None = None
    email_id: int | None = Field(default=None, description="绑定处理的邮件 ID")
    context: dict[str, Any] | None = Field(default=None, description="运行上下文，可含 email_id")


class ResumeReviewRequest(BaseModel):
    task_id: str = Field(description="运行返回的 task_id")
    decision: str = Field(description="approve 通过 / reject 驳回")
    draft: str | None = Field(default=None, description="修改后的回复草稿")
    comment: str | None = Field(default=None, description="审核意见；驳回时按节点配置可能必填")
    reviewer: str | None = Field(default=None, description="审核人显示名")


class TriggerFromEmailRequest(BaseModel):
    """邮件页用户确认「读取并智能处理」后触发工作流。"""

    email_id: int = Field(description="要处理的邮件 ID")
    workflow_id: str | None = Field(
        default=None,
        description="可选；不传则自动选择该用户的邮件类工作流，没有则创建默认「智能邮件处理」",
    )


async def _persist_run_result(
    db: AsyncSession,
    *,
    task_id: str,
    result: dict[str, Any],
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> None:
    output = result.get("output") if isinstance(result.get("output"), dict) else {}
    logs = output.get("logs") if isinstance(output.get("logs"), list) else []
    context = output.get("context") if isinstance(output.get("context"), dict) else {}
    status = str(result.get("status") or "failed")
    paused = None
    if status == "waiting_human":
        pending = output.get("pending_review") if isinstance(output.get("pending_review"), dict) else {}
        paused = pending.get("node_id") or result.get("next_action", {}).get("node_id")

    await finalize_run_record(
        db,
        task_id=task_id,
        status=status,
        logs=logs,
        context={
            **context,
            "nodes": nodes,
            "edges": edges,
            # 以 run 记录归属为准，避免 runner context 与 DB owner 分裂
            "owner_id": context.get("owner_id"),
        },
        result_snapshot=result,
        paused_node_id=str(paused) if paused else None,
    )
    # 强制 context.owner_id 与 run.owner_id 一致
    result_row = await db.execute(select(WorkflowRun).where(WorkflowRun.task_id == task_id))
    run = result_row.scalar_one_or_none()
    if run is not None and run.owner_id:
        ctx = dict(run.context or {})
        if ctx.get("owner_id") != run.owner_id:
            ctx["owner_id"] = run.owner_id
        if not str(ctx.get("pc_notify_owner_id") or "").strip():
            ctx["pc_notify_owner_id"] = run.owner_id
        # 演示：默认同步到小程序「王主管」审核；保留交办经办人等已有 notify
        from app.core.auth import owner_id_for_demo_account

        boss_id = owner_id_for_demo_account("boss")
        staff_id = owner_id_for_demo_account("staff")
        if not str(ctx.get("reviewer_owner_id") or "").strip():
            ctx["reviewer_owner_id"] = boss_id
        prev_notify = {
            str(x).strip()
            for x in (ctx.get("mobile_notify_owner_ids") or [])
            if str(x).strip()
        }
        assignee_ids = {
            str(x).strip()
            for x in (ctx.get("dispatch_assignee_owner_ids") or [])
            if str(x).strip()
        }
        notify_ids = {
            str(run.owner_id).strip(),
            boss_id,
            staff_id,
            str(ctx.get("reviewer_owner_id") or "").strip(),
            *prev_notify,
            *assignee_ids,
        }
        notify_ids = {x for x in notify_ids if x}
        ctx["mobile_notify_owner_ids"] = sorted(notify_ids)
        run.context = ctx
    await db.commit()

    # 到达人工审核：PC 弹窗由前端处理；同步提醒小程序演示账号 + 发起方
    if status == "waiting_human" and run is not None and run.owner_id:
        from app.services import mobile_push_demo_service as push_svc

        ctx = run.context if isinstance(run.context, dict) else {}
        pending = ctx.get("pending_review") if isinstance(ctx.get("pending_review"), dict) else {}
        subject = str(pending.get("email_subject") or run.name or "待审任务")
        draft = str(pending.get("draft") or ctx.get("draft") or "")
        recipients = set(ctx.get("mobile_notify_owner_ids") or [])
        recipients.add(str(run.owner_id).strip())
        for target in recipients:
            if not target:
                continue
            push_svc.enqueue_human_review_notice(
                target_owner_id=target,
                task_id=run.task_id,
                workflow_id=run.workflow_id,
                subject=subject,
                preview=draft,
                from_owner_id=str(ctx.get("pc_notify_owner_id") or run.owner_id),
            )


@router.post("/")
@router.post("")
async def save_workflow(
    body: SaveWorkflowRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    check_rate_limit(owner_id, "workflow:save")
    workflow_id = body.workflow_id or f"workflow_{uuid4().hex[:10]}"
    workflow = await _resolve_workflow(
        db, workflow_id, owner_id, allow_reclaim_ghost=True
    )
    if workflow is None:
        workflow = Workflow(
            id=workflow_id,
            owner_id=owner_id,
            name=body.name,
            nodes=body.nodes,
            edges=body.edges,
        )
        db.add(workflow)
    else:
        workflow.name = body.name
        workflow.nodes = body.nodes
        workflow.edges = body.edges
        workflow.version += 1
    await db.commit()
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "workflow_id": workflow_id,
            "name": body.name,
            "node_count": len(body.nodes),
            "edge_count": len(body.edges),
        },
    }


@router.get("/")
@router.get("")
async def list_workflows(
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(Workflow)
            .where(Workflow.owner_id == owner_id)
            .order_by(Workflow.updated_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return {
        "code": 0,
        "message": "ok",
        "data": [
            {
                "workflow_id": row.id,
                "name": row.name,
                "status": row.status,
                "version": row.version,
                "node_count": len(row.nodes or []),
                "edge_count": len(row.edges or []),
                "updated_at": to_iso_utc(row.updated_at),
            }
            for row in rows
        ],
    }


@router.get("/pending-reviews")
async def list_pending_review_inbox(
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(20, ge=1, le=50),
):
    """跨工作流待人审列表（移动决策端 / 待办台）。"""
    items = await list_pending_reviews(db, owner_id=owner_id, limit=limit)
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "items": items,
            "total": len(items),
            "status": "waiting_human",
        },
    }


@router.get("/observe/runs")
async def observe_recent_runs(
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(20, ge=1, le=50),
    status: str | None = Query(None, description="可选：running/waiting_human/success/failed"),
):
    """编排观测台：跨工作流最近 Run 列表。"""
    items = await list_recent_runs(db, owner_id=owner_id, limit=limit, status=status)
    return {
        "code": 0,
        "message": "ok",
        "data": {"items": items, "total": len(items)},
    }


@router.get("/observe/{task_id}")
async def observe_run_snapshot(
    task_id: str,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """编排观测台：单次 Run 的 Superstep / 节点态 / 模块调用探针。"""
    run = await get_run_detail(db, task_id=task_id, owner_id=owner_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return {"code": 0, "message": "ok", "data": build_observe_snapshot(run)}


@router.get("/pending/{task_id}")
async def get_pending_review(
    task_id: str,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """查询人工审核暂停态是否仍有效（页面离开后恢复用）。"""
    run = await get_pending_run_db(db, task_id, owner_id=owner_id)
    if run is None:
        raise HTTPException(status_code=404, detail="pending review not found")

    pending = db_pending_to_dict(run)
    ctx = pending.get("context") if isinstance(pending.get("context"), dict) else {}
    review = ctx.get("pending_review") if isinstance(ctx.get("pending_review"), dict) else {}
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "task_id": task_id,
            "workflow_id": pending.get("workflow_id"),
            "name": pending.get("name"),
            "paused_node_id": pending.get("paused_node_id"),
            "draft": review.get("draft") or ctx.get("draft") or "",
            "email_id": review.get("email_id") or ctx.get("email_id"),
            "email_subject": review.get("email_subject"),
            "draft_email_id": review.get("draft_email_id") or ctx.get("draft_email_id"),
            "require_reason": bool(review.get("require_reason", True)),
            "status": "waiting_human",
        },
    }


@router.post("/ai-rewrite")
async def ai_rewrite_pending_draft(
    body: AiRewriteDraftRequest,
    owner_id: str = Depends(get_owner_id),
):
    """待审草稿 AI 改写（小程序：更简洁 / 更正式 / 补跟进）。"""
    check_rate_limit(owner_id, "workflow:ai-rewrite")
    data = await mobile_ai_service.rewrite_review_draft(
        body.draft,
        style=body.style,
        subject=body.subject,
        comment=body.comment,
    )
    return {"code": 0, "message": "ok", "data": data}


@router.post("/trigger-from-email")
async def trigger_workflow_from_email(
    body: TriggerFromEmailRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """用户在邮件页确认后触发工作流（注入 email_id，无需手填）。"""
    check_rate_limit(owner_id, "workflow:run")

    email = await get_owned_email(db, email_id=body.email_id, owner_id=owner_id)
    if email is None:
        raise HTTPException(status_code=404, detail="邮件不存在或无权访问")

    try:
        workflow = await resolve_trigger_workflow(
            db, owner_id=owner_id, workflow_id=body.workflow_id
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    name = workflow.name or "智能邮件处理流程"
    nodes = list(workflow.nodes or [])
    edges = list(workflow.edges or [])
    if not nodes:
        raise HTTPException(status_code=400, detail="工作流节点为空，请先在工作流页配置")

    initial_context: dict[str, Any] = {
        "owner_id": owner_id,
        "pc_notify_owner_id": owner_id,
        "email_id": body.email_id,
        "trigger": "user_confirm",
        "account_email": (email.mailbox or "").strip() or None,
    }

    task_id = f"task_{uuid4().hex[:10]}"
    run_record = await create_run_record(
        db,
        workflow_id=workflow.id,
        name=name,
        nodes=nodes,
        edges=edges,
        owner_id=owner_id,
        task_id=task_id,
    )
    await db.commit()

    try:
        from app.agents.orchestrator.workflow_runner import build_and_run_workflow

        result = await run_in_threadpool(
            build_and_run_workflow,
            name=name,
            nodes=nodes,
            edges=edges,
            initial_context=initial_context,
            workflow_id=workflow.id,
            task_id=task_id,
        )
    except Exception as exc:
        await finalize_run_record(
            db,
            task_id=task_id,
            status="failed",
            logs=[{"level": "error", "message": str(exc)}],
            context=initial_context,
            result_snapshot={"status": "failed", "task_id": task_id},
            paused_node_id=None,
        )
        await db.commit()
        raise HTTPException(status_code=500, detail=f"工作流执行失败：{exc}") from exc

    result["output"] = {
        **result.get("output", {}),
        "workflow_id": workflow.id,
        "run_id": run_record.id,
        "email_id": body.email_id,
        "email_subject": email.subject,
        "trigger": "user_confirm",
    }

    await _persist_run_result(
        db,
        task_id=task_id,
        result=result,
        nodes=nodes,
        edges=edges,
    )

    return {
        "code": 0,
        "message": "ok",
        "data": {
            **result,
            "workflow_id": workflow.id,
            "workflow_name": name,
            "email_id": body.email_id,
            "email_subject": email.subject,
        },
    }


@router.get("/{workflow_id}/runs")
async def workflow_run_history(
    workflow_id: str,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """执行历史与成功率统计。"""
    workflow = await _resolve_workflow(db, workflow_id, owner_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="workflow not found")
    await db.commit()

    data = await list_workflow_runs(
        db,
        workflow_id=workflow_id,
        owner_id=owner_id,
        page=page,
        page_size=page_size,
    )
    return {"code": 0, "message": "ok", "data": data}


@router.get("/runs/{task_id}")
async def workflow_run_detail(
    task_id: str,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    run = await get_run_detail(db, task_id=task_id, owner_id=owner_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "run_id": run.id,
            "task_id": run.task_id,
            "workflow_id": run.workflow_id,
            "name": run.name,
            "status": run.status,
            "review_decision": run.review_decision,
            "logs": run.logs if isinstance(run.logs, list) else [],
            "context": run.context if isinstance(run.context, dict) else {},
            "result": run.result_snapshot if isinstance(run.result_snapshot, dict) else {},
            "started_at": to_iso_utc(run.started_at),
            "finished_at": to_iso_utc(run.finished_at),
        },
    }


@router.get("/{workflow_id}")
async def get_workflow(
    workflow_id: str,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    workflow = await _resolve_workflow(db, workflow_id, owner_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="workflow not found")
    await db.commit()
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "workflow_id": workflow.id,
            "name": workflow.name,
            "description": workflow.description,
            "nodes": workflow.nodes,
            "edges": workflow.edges,
            "status": workflow.status,
            "version": workflow.version,
            "updated_at": to_iso_utc(workflow.updated_at),
        },
    }


@router.post("/{workflow_id}/run")
async def run_workflow(
    workflow_id: str,
    body: RunWorkflowRequest | None = None,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    check_rate_limit(owner_id, "workflow:run")
    stored = await _resolve_workflow(
        db, workflow_id, owner_id, allow_reclaim_ghost=True
    )

    if body and body.nodes is not None:
        name = body.name or (stored.name if stored else "未命名流程")
        nodes = body.nodes
        edges = body.edges or []
        if stored is None:
            stored = Workflow(id=workflow_id, owner_id=owner_id, name=name, nodes=nodes, edges=edges)
            db.add(stored)
        else:
            stored.name = name
            stored.nodes = nodes
            stored.edges = edges
    elif stored:
        name = stored.name
        nodes = stored.nodes
        edges = stored.edges
    else:
        raise HTTPException(
            status_code=404,
            detail="workflow not found；请先保存，或在运行请求中附带 nodes/edges",
        )

    initial_context: dict[str, Any] = {"owner_id": owner_id}
    if body and body.context:
        initial_context.update(body.context)
    # 禁止客户端通过 context 覆盖归属（否则草稿与 run.owner_id 会分裂）
    initial_context["owner_id"] = owner_id
    initial_context.setdefault("pc_notify_owner_id", owner_id)
    if body and body.email_id is not None:
        initial_context["email_id"] = body.email_id

    task_id = f"task_{uuid4().hex[:10]}"
    run_record = await create_run_record(
        db,
        workflow_id=workflow_id,
        name=name,
        nodes=nodes,
        edges=edges,
        owner_id=owner_id,
        task_id=task_id,
    )
    await db.commit()

    try:
        from app.agents.orchestrator.workflow_runner import build_and_run_workflow

        result = await run_in_threadpool(
            build_and_run_workflow,
            name=name,
            nodes=nodes,
            edges=edges,
            initial_context=initial_context,
            workflow_id=workflow_id,
            task_id=task_id,
        )
    except Exception as exc:
        await finalize_run_record(
            db,
            task_id=task_id,
            status="failed",
            logs=[{"level": "error", "message": str(exc)}],
            context=initial_context,
            result_snapshot={"status": "failed", "task_id": task_id},
            paused_node_id=None,
        )
        await db.commit()
        raise

    result["output"] = {
        **result.get("output", {}),
        "workflow_id": workflow_id,
        "run_id": run_record.id,
    }

    await _persist_run_result(
        db,
        task_id=task_id,
        result=result,
        nodes=nodes,
        edges=edges,
    )

    return {"code": 0, "message": "ok", "data": result}


@router.post("/{workflow_id}/resume")
async def resume_workflow(
    workflow_id: str,
    body: ResumeReviewRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """人工审核通过/驳回后继续执行流程（幂等）。"""
    check_rate_limit(owner_id, "workflow:resume")

    # 谁持有这条待审 run，谁就可以审；不强制本人拥有流程模板（PC 推手机演示场景）
    pending_run = await get_pending_run_db(db, body.task_id, owner_id=owner_id)
    if pending_run is not None and pending_run.workflow_id == workflow_id:
        workflow = await db.get(Workflow, workflow_id)
        if workflow is None:
            raise HTTPException(status_code=404, detail="workflow not found")
    else:
        workflow = await _resolve_workflow(db, workflow_id, owner_id)
        if workflow is None:
            raise HTTPException(status_code=404, detail="workflow not found")
    await db.commit()

    decision_norm = (body.decision or "").strip().lower()
    if decision_norm in {"approve", "approved", "通过", "pass"}:
        decision_norm = "approve"
    elif decision_norm in {"reject", "rejected", "驳回", "deny"}:
        decision_norm = "reject"
    else:
        raise HTTPException(status_code=400, detail="decision 须为 approve 或 reject")

    claim_status, run = await claim_review_decision(
        db,
        task_id=body.task_id,
        decision=decision_norm,
        owner_id=owner_id,
    )
    await db.commit()

    if claim_status == "not_found":
        raise HTTPException(status_code=404, detail="待审核任务不存在或已过期，请重新运行流程")
    if claim_status == "forbidden":
        raise HTTPException(
            status_code=403,
            detail="无权审核此任务（任务已归属其他账号；若已推手机请在手机待审处理，或用发起账号取回）",
        )
    if claim_status == "already_reviewed" and run and run.result_snapshot:
        cached = dict(run.result_snapshot)
        cached["output"] = {
            **cached.get("output", {}),
            "workflow_id": workflow_id,
            "idempotent": True,
        }
        return {"code": 0, "message": "ok (idempotent)", "data": cached}
    if claim_status in ("not_pending", "conflict") or run is None:
        raise HTTPException(status_code=409, detail="任务状态冲突，请刷新后重试")

    pending = db_pending_to_dict(run)
    try:
        result = await run_in_threadpool(
            resume_workflow_review,
            task_id=body.task_id,
            decision=body.decision,
            draft=body.draft,
            comment=body.comment,
            reviewer=body.reviewer or owner_id[:8],
            pending=pending,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    result["output"] = {
        **result.get("output", {}),
        "workflow_id": workflow_id,
    }

    nodes = list(run.nodes or [])
    edges = list(run.edges or [])
    # 审前回传目标（推手机后 owner 可能已是手机账号）
    pre_ctx = run.context if isinstance(run.context, dict) else {}
    pc_notify = str(pre_ctx.get("pc_notify_owner_id") or "").strip()
    pending_meta = (
        pre_ctx.get("pending_review") if isinstance(pre_ctx.get("pending_review"), dict) else {}
    )
    subject = str(pending_meta.get("email_subject") or run.name or "")
    run_name = str(run.name or "工作流")

    await _persist_run_result(
        db,
        task_id=body.task_id,
        result=result,
        nodes=nodes,
        edges=edges,
    )

    # 回传给 PC 发起方（与审的人不同，或同账号也提示「已处理」）
    notify_target = pc_notify or (owner_id if body.reviewer else "")
    # 始终通知 pc_notify；若无记录则通知当前审的人以外的「原 owner」不了就跳过同端自审噪音：
    # 有 pc_notify → 一定回传；无 pc_notify 且审的人就是 run 原账号 → 也回传一条方便 PC 刷新感知
    if not notify_target:
        notify_target = owner_id
    try:
        from app.services import mobile_push_demo_service as push_svc

        push_svc.record_review_result(
            target_owner_id=notify_target,
            task_id=body.task_id,
            workflow_id=workflow_id,
            decision=decision_norm,
            reviewer=body.reviewer or owner_id[:8],
            run_status=str(result.get("status") or ""),
            title=run_name,
            subject=subject,
            comment=(body.comment or "")[:200],
            source=(
                "mobile"
                if (pc_notify and pc_notify != owner_id)
                or any(
                    tip in str(body.reviewer or "")
                    for tip in ("专员", "小李", "王主管", "手机")
                )
                else "resume"
            ),
        )
    except Exception:
        pass

    return {"code": 0, "message": "ok", "data": result}
