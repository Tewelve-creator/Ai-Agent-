"""任务派发 API（方案 B：移动任务编排器）。"""

from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_owner_id
from app.core.rate_limit import check_rate_limit
from app.db.session import get_db
from app.services import mobile_ai_service, task_dispatch_service as svc

router = APIRouter()


class CreateDispatchRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    description: str = ""
    assignee_label: str = "一线专员"
    assignee_owner_id: str = ""
    priority: str = "normal"
    email_id: int | None = None
    workflow_id: str | None = None
    due_hours: float = 4
    mailbox: str = ""
    dispatcher_label: str = ""


class TransitionRequest(BaseModel):
    workflow_run_task_id: str | None = None
    note: str = ""
    actor_label: str = ""


class ReassignRequest(BaseModel):
    assignee_label: str
    assignee_owner_id: str = ""
    extend_hours: float = 2


class AiParseDispatchRequest(BaseModel):
    utterance: str = Field(..., min_length=1, max_length=500)


class AiAssistDispatchRequest(BaseModel):
    kind: str = Field(..., description="note|leave|support")
    title: str = ""
    description: str = ""
    hint: str = Field("", max_length=200)
    dispatch_id: str = ""


class MeetingSharePayload(BaseModel):
    meeting_code: str = Field("", max_length=32)
    join_url: str = Field("", max_length=500)
    room_name: str = Field("", max_length=120)
    title: str = Field("", max_length=200)
    start_at: str = Field("", max_length=64)
    end_at: str = Field("", max_length=64)
    event_id: int | None = None


class DispatchMessageRequest(BaseModel):
    text: str = Field("", max_length=500)
    actor_role: str = ""
    actor_label: str = ""
    kind: str = Field("chat", description="chat|urge|meeting")
    meeting: MeetingSharePayload | None = None


class ClaimRequest(BaseModel):
    actor_label: str = ""


class SeedDefenseRequest(BaseModel):
    boss_owner_id: str = Field(..., min_length=1, max_length=64)
    staff_owner_id: str = ""
    boss_label: str = "王主管"
    staff_label: str = "小李专员"
    replace: bool = True


def _transition_error(status: str, *, action: str) -> None:
    if status == "not_found":
        raise HTTPException(status_code=404, detail="任务不存在")
    if status == "forbidden":
        raise HTTPException(status_code=403, detail=f"当前账号无权{action}")
    if status == "invalid_transition":
        raise HTTPException(status_code=409, detail=f"当前任务状态不能{action}，请刷新后重试")


class BroadcastAnnounceRequest(BaseModel):
    title: str = Field("全体通告任务", max_length=300)
    description: str = Field("", max_length=2000)
    priority: str = Field("high", description="low|normal|high")
    due_hours: float = Field(8, ge=0.1, le=168)
    dispatcher_label: str = Field("", max_length=120)
    scope: str = Field("all_demo_staff", description="all_demo_staff|custom")
    target_owner_ids: list[str] = Field(default_factory=list)
    task_kind: str = Field("announce", description="announce|assign|followup|urgent")


class IssueDispatchRequest(BaseModel):
    """上级下发：选任务类型 + 单独/全体。"""

    task_kind: str = Field("assign", description="announce|assign|followup|urgent")
    scope: str = Field("one", description="one|all")
    target_owner_id: str = Field("", max_length=64)
    title: str = Field("", max_length=300)
    description: str = Field("", max_length=2000)
    priority: str = Field("", description="空则按任务类型默认")
    due_hours: float = Field(0, ge=0, le=168, description="0 则按类型默认")
    dispatcher_label: str = Field("", max_length=120)
    assignee_label: str = Field("", max_length=120)
    workflow_id: str = Field("", max_length=64, description="可选：关联 AI 工作流")
    start_workflow: bool = Field(False, description="有 workflow_id 时是否立即启动")


async def _execute_dispatch_workflow_job(
    *,
    workflow_id: str,
    name: str,
    nodes: list,
    edges: list,
    task_id: str,
    initial_context: dict,
) -> None:
    """后台跑交办联动工作流，避免「发出」接口被邮件抽取/LLM 拖死。"""
    import logging

    from fastapi.concurrency import run_in_threadpool

    from app.db.session import SessionLocal
    from app.services.workflow_run_service import finalize_run_record

    logger = logging.getLogger("app.dispatch.workflow")
    async with SessionLocal() as db:
        try:
            from app.agents.orchestrator.workflow_runner import build_and_run_workflow
            from app.api.v1.endpoints.workflow import _persist_run_result

            result = await run_in_threadpool(
                build_and_run_workflow,
                name=name,
                nodes=nodes,
                edges=edges,
                initial_context=initial_context,
                workflow_id=workflow_id,
                task_id=task_id,
            )
            result = result or {"status": "success", "task_id": task_id}
            result["output"] = {
                **(result.get("output") if isinstance(result.get("output"), dict) else {}),
                "workflow_id": workflow_id,
            }
            await _persist_run_result(
                db,
                task_id=task_id,
                result=result,
                nodes=nodes,
                edges=edges,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("交办联动工作流后台执行失败 task_id=%s", task_id)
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


async def _start_workflow_for_issue(
    db: AsyncSession,
    *,
    owner_id: str,
    workflow_id: str,
    title: str,
    description: str,
    task_kind: str,
    scope: str,
    dispatch_ids: list[str],
    notify_owner_ids: list[str] | None = None,
    background_tasks: BackgroundTasks | None = None,
) -> dict:
    """下发后启动关联工作流：先写回 task_id 并立即返回；实际跑图可后台执行。"""
    from uuid import uuid4

    from fastapi.concurrency import run_in_threadpool
    from sqlalchemy import select

    from app.core.auth import owner_id_for_demo_account
    from app.models.workflow import TaskDispatch, Workflow
    from app.services.workflow_run_service import create_run_record, finalize_run_record

    wf_id = (workflow_id or "").strip()
    row = await db.scalar(select(Workflow).where(Workflow.id == wf_id))
    if row is None:
        raise HTTPException(status_code=404, detail="关联的工作流不存在，请先在智能流程中保存")
    name = row.name or "未命名流程"
    nodes = row.nodes or []
    edges = row.edges or []
    if not nodes:
        raise HTTPException(status_code=400, detail="工作流尚无节点，请先在画布配置后再关联")

    assignee_ids: set[str] = set()
    for did in dispatch_ids:
        drow = await db.get(TaskDispatch, did)
        if drow is None:
            continue
        aid = (drow.assignee_owner_id or "").strip()
        if aid:
            assignee_ids.add(aid)
    for oid in notify_owner_ids or []:
        if (oid or "").strip():
            assignee_ids.add(oid.strip())

    notify_ids = {
        owner_id,
        owner_id_for_demo_account("boss"),
        owner_id_for_demo_account("staff"),
        *assignee_ids,
    }
    notify_ids = {x for x in notify_ids if x}

    task_id = f"task_{uuid4().hex[:10]}"
    initial_context = {
        "owner_id": owner_id,
        "pc_notify_owner_id": owner_id,
        "source": "task_dispatch_issue",
        "skip_inbox_email": True,
        "dispatch_title": title,
        "dispatch_description": description,
        "dispatch_task_kind": task_kind,
        "dispatch_scope": scope,
        "dispatch_ids": dispatch_ids,
        "dispatch_id": dispatch_ids[0] if dispatch_ids else "",
        "mobile_notify_owner_ids": sorted(notify_ids),
        "dispatch_assignee_owner_ids": sorted(assignee_ids),
        # 供 mock / AI 生成用，避免无邮件时草稿空洞
        "email": {"subject": title, "body": description, "has_attachment": False},
    }
    await create_run_record(
        db,
        workflow_id=wf_id,
        name=name,
        nodes=nodes,
        edges=edges,
        owner_id=owner_id,
        task_id=task_id,
    )
    items = await svc.bind_workflow_run_to_dispatches(
        db,
        dispatch_ids=dispatch_ids,
        workflow_id=wf_id,
        workflow_run_task_id=task_id,
        workflow_name=name,
    )

    # 优先后台执行：交办发出秒回，流程慢慢跑到人审
    if background_tasks is not None:
        background_tasks.add_task(
            _execute_dispatch_workflow_job,
            workflow_id=wf_id,
            name=name,
            nodes=list(nodes),
            edges=list(edges),
            task_id=task_id,
            initial_context=dict(initial_context),
        )
        return {
            "workflow_id": wf_id,
            "workflow_name": name,
            "workflow_run_task_id": task_id,
            "workflow_status": "running",
            "async": True,
            "items": items,
        }

    try:
        from app.agents.orchestrator.workflow_runner import build_and_run_workflow
        from app.api.v1.endpoints.workflow import _persist_run_result

        result = await run_in_threadpool(
            build_and_run_workflow,
            name=name,
            nodes=nodes,
            edges=edges,
            initial_context=initial_context,
            workflow_id=wf_id,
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
        raise HTTPException(status_code=500, detail=f"工作流启动失败：{exc}") from exc

    result = result or {"status": "success", "task_id": task_id}
    result["output"] = {
        **(result.get("output") if isinstance(result.get("output"), dict) else {}),
        "workflow_id": wf_id,
    }
    await _persist_run_result(
        db,
        task_id=task_id,
        result=result,
        nodes=nodes,
        edges=edges,
    )
    status = str(result.get("status") or "success")
    return {
        "workflow_id": wf_id,
        "workflow_name": name,
        "workflow_run_task_id": task_id,
        "workflow_status": status,
        "async": False,
        "items": items,
    }


@router.post("/ai-parse")
async def ai_parse_dispatch(
    body: AiParseDispatchRequest,
    owner_id: str = Depends(get_owner_id),
):
    """一句话交办 → 标题 / 说明 / 优先级 / 时限（小程序用）。"""
    check_rate_limit(owner_id, "dispatch:ai-parse")
    data = await mobile_ai_service.parse_dispatch_utterance(body.utterance)
    return {"code": 0, "message": "ok", "data": data}


@router.post("/ai-assist")
async def ai_assist_dispatch(
    body: AiAssistDispatchRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """下属事单 AI：附说明 / 请假条 / 请求支援文案。"""
    check_rate_limit(owner_id, "dispatch:ai-assist")
    title = (body.title or "").strip()
    description = (body.description or "").strip()
    if body.dispatch_id:
        row = await svc.get_dispatch(db, dispatch_id=body.dispatch_id, owner_id=owner_id)
        if row is not None:
            title = title or (row.title or "")
            description = description or (row.description or "")
    kind = (body.kind or "note").strip().lower()
    if kind not in {"note", "leave", "support"}:
        raise HTTPException(status_code=400, detail="kind 仅支持 note|leave|support")
    data = await mobile_ai_service.assist_staff_dispatch_message(
        kind,
        title=title,
        description=description,
        hint=body.hint or "",
    )
    return {"code": 0, "message": "ok", "data": data}


@router.post("/demo/seed-defense")
async def seed_defense_dispatch_demo(
    body: SeedDefenseRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """灌入答辩演示交办 + 客户邮件（可重复执行，默认先清旧演示数据）。"""
    check_rate_limit(owner_id, "dispatch:seed-defense")
    staff = (body.staff_owner_id or "").strip()
    if owner_id not in {body.boss_owner_id, staff} and staff:
        raise HTTPException(status_code=403, detail="仅演示账号本人可灌入数据")
    if not staff and owner_id != body.boss_owner_id:
        raise HTTPException(status_code=403, detail="仅演示账号本人可灌入数据")

    from app.services import defense_demo_service

    data = await defense_demo_service.seed_defense_demo(
        db,
        boss_owner_id=body.boss_owner_id,
        staff_owner_id=body.staff_owner_id,
        boss_label=body.boss_label,
        staff_label=body.staff_label,
        replace=body.replace,
    )
    return {"code": 0, "message": "ok", "data": data}


@router.post("/broadcast-announce", summary="上级下发通告任务给全体下属")
async def broadcast_announce_dispatch(
    body: BroadcastAnnounceRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """通告任务 Demo：一点下发 → 演示下属任务中心待领取可见。"""
    check_rate_limit(owner_id, "dispatch:broadcast-announce")
    data = await svc.broadcast_announce_task(
        db,
        dispatcher_id=owner_id,
        dispatcher_label=body.dispatcher_label or owner_id[:8],
        title=body.title,
        description=body.description,
        priority=body.priority,
        due_hours=body.due_hours,
        scope=body.scope,
        target_owner_ids=body.target_owner_ids,
        task_kind=body.task_kind,
    )
    if data["target_count"] <= 0:
        raise HTTPException(status_code=400, detail="没有可下发的下属账号")
    return {"code": 0, "message": "ok", "data": data}


@router.get("/targets", summary="上级下发可选经办人")
async def list_dispatch_targets(owner_id: str = Depends(get_owner_id)):
    items = svc.list_issue_targets(exclude_owner_id=owner_id)
    return {"code": 0, "message": "ok", "data": {"items": items, "total": len(items)}}


@router.post("/issue", summary="上级下发任务（类型 + 单独/全体）")
async def issue_dispatch(
    body: IssueDispatchRequest,
    background_tasks: BackgroundTasks,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    check_rate_limit(owner_id, "dispatch:issue")
    kind = (body.task_kind or "assign").strip().lower()
    if kind not in {"announce", "assign", "followup", "urgent"}:
        raise HTTPException(status_code=400, detail="task_kind 仅支持 announce|assign|followup|urgent")
    scope = (body.scope or "one").strip().lower()
    if scope not in {"one", "all"}:
        raise HTTPException(status_code=400, detail="scope 仅支持 one|all")

    kind_defaults = {
        "announce": ("通告任务", "请查收通告并按要求办理。", "high", 8.0),
        "assign": ("工作交办", "请按说明办理并及时回传进展。", "normal", 4.0),
        "followup": ("跟进催办", "请尽快跟进本事项并反馈结果。", "high", 4.0),
        "urgent": ("紧急事项", "紧急任务，请优先处理并同步进展。", "high", 2.0),
    }
    d_title, d_desc, d_pri, d_due = kind_defaults[kind]
    title = (body.title or "").strip() or d_title
    description = (body.description or "").strip() or d_desc
    priority = (body.priority or "").strip() or d_pri
    due_hours = body.due_hours if body.due_hours and body.due_hours > 0 else d_due
    dispatcher_label = (body.dispatcher_label or owner_id[:8]).strip()
    workflow_id = (body.workflow_id or "").strip()

    if scope == "all":
        all_target_ids = [
            str(item["owner_id"])
            for item in svc.list_issue_targets(exclude_owner_id=owner_id)
        ]
        data = await svc.broadcast_announce_task(
            db,
            dispatcher_id=owner_id,
            dispatcher_label=dispatcher_label,
            title=title,
            description=description,
            priority=priority,
            due_hours=due_hours,
            scope="custom",
            target_owner_ids=all_target_ids,
            task_kind=kind,
            workflow_id=workflow_id or None,
        )
        if data["target_count"] <= 0:
            raise HTTPException(status_code=400, detail="没有可下发的下属账号")
        payload = {**data, "scope": "all"}
    else:
        target_id = (body.target_owner_id or "").strip()
        if not target_id:
            targets = svc.list_issue_targets(exclude_owner_id=owner_id)
            if not targets:
                raise HTTPException(status_code=400, detail="请选择下发对象")
            target_id = str(targets[0]["owner_id"])

        target_meta = next(
            (
                t
                for t in svc.list_issue_targets(exclude_owner_id=owner_id)
                if t["owner_id"] == target_id
            ),
            None,
        )
        if target_meta is None:
            raise HTTPException(status_code=400, detail="所选经办人不在当前 RBAC 用户目录中")
        assignee_label = (
            (body.assignee_label or "").strip()
            or (target_meta or {}).get("label")
            or "一线专员"
        )
        row = await svc.create_dispatch(
            db,
            dispatcher_id=owner_id,
            dispatcher_label=dispatcher_label,
            title=title,
            description=description,
            assignee_label=assignee_label,
            assignee_owner_id=target_id,
            priority=priority,
            due_hours=due_hours,
            workflow_id=workflow_id or None,
            extra_patch={
                "is_announce": kind == "announce",
                "demo_kind": kind,
                "task_kind": kind,
                "issue_scope": "one",
                "linked_workflow_id": workflow_id or None,
            },
        )
        item = svc.dispatch_to_dict(row)
        payload = {
            "batch_id": row.id,
            "title": title,
            "task_kind": kind,
            "scope": "one",
            "workflow_id": workflow_id or None,
            "target_count": 1,
            "targets": [target_id],
            "items": [item],
        }

    if workflow_id and body.start_workflow:
        dispatch_ids = [str(x.get("id")) for x in (payload.get("items") or []) if x.get("id")]
        try:
            check_rate_limit(owner_id, "workflow:run")
            wf_info = await _start_workflow_for_issue(
                db,
                owner_id=owner_id,
                workflow_id=workflow_id,
                title=title,
                description=description,
                task_kind=kind,
                scope=scope,
                dispatch_ids=dispatch_ids,
                background_tasks=background_tasks,
            )
            if wf_info.get("items"):
                payload["items"] = wf_info["items"]
            payload["workflow"] = {
                "workflow_id": wf_info["workflow_id"],
                "workflow_name": wf_info["workflow_name"],
                "workflow_run_task_id": wf_info["workflow_run_task_id"],
                "status": wf_info["workflow_status"],
                "started": True,
                "async": bool(wf_info.get("async")),
            }
        except HTTPException as exc:
            # 交办已成功：工作流失败不回滚下发
            detail = exc.detail if isinstance(exc.detail, str) else "工作流启动失败"
            payload["workflow"] = {
                "workflow_id": workflow_id,
                "started": False,
                "error": detail,
            }
        except Exception as exc:  # noqa: BLE001
            payload["workflow"] = {
                "workflow_id": workflow_id,
                "started": False,
                "error": f"工作流启动失败：{exc}",
            }
    elif workflow_id:
        payload["workflow"] = {
            "workflow_id": workflow_id,
            "started": False,
        }

    return {"code": 0, "message": "ok", "data": payload}


@router.post("")
@router.post("/")
async def create_task_dispatch(
    body: CreateDispatchRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    check_rate_limit(owner_id, "dispatch:create")
    row = await svc.create_dispatch(
        db,
        dispatcher_id=owner_id,
        dispatcher_label=body.dispatcher_label or owner_id[:8],
        title=body.title,
        description=body.description,
        assignee_label=body.assignee_label,
        assignee_owner_id=body.assignee_owner_id,
        priority=body.priority,
        email_id=body.email_id,
        workflow_id=body.workflow_id,
        due_hours=body.due_hours,
        mailbox=body.mailbox,
    )
    data = svc.dispatch_to_dict(row)
    data["next_actions"] = {
        "claim": f"/api/v1/dispatch/{row.id}/claim",
        "observe": "/m/observe",
        "mail": f"/email?folder=inbox&id={row.notify_email_id}" if row.notify_email_id else None,
        "trigger_workflow": (
            f"/api/v1/workflow/trigger-from-email"
            if body.email_id
            else None
        ),
    }
    return {"code": 0, "message": "ok", "data": data}


@router.get("")
@router.get("/")
async def list_task_dispatches(
    box: str = Query("inbox", description="dispatched|inbox|active|all"),
    limit: int = Query(30, ge=1, le=80),
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    rows = await svc.list_dispatches(db, owner_id=owner_id, box=box, limit=limit)
    items = [svc.dispatch_to_dict(r) for r in rows]
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "box": box,
            "items": items,
            "total": len(items),
            "state_machine": ["dispatched", "claimed", "in_progress", "in_review", "done"],
        },
    }


@router.get("/{dispatch_id}")
async def get_task_dispatch(
    dispatch_id: str,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    row = await svc.get_dispatch(db, dispatch_id=dispatch_id, owner_id=owner_id)
    if row is None:
        raise HTTPException(status_code=404, detail="dispatch not found")
    return {"code": 0, "message": "ok", "data": svc.dispatch_to_dict(row)}


async def _grant_dispatch_run_visibility(
    db: AsyncSession, *, task_id: str, viewer_owner_id: str
) -> None:
    """领取后把经办人写入 run 的 mobile_notify，便于小程序观测/待审。"""
    from sqlalchemy import select

    from app.models.workflow import WorkflowRun

    tid = (task_id or "").strip()
    oid = (viewer_owner_id or "").strip()
    if not tid or not oid:
        return
    run = await db.scalar(select(WorkflowRun).where(WorkflowRun.task_id == tid))
    if run is None:
        return
    ctx = dict(run.context or {})
    ids = {str(x).strip() for x in (ctx.get("mobile_notify_owner_ids") or []) if str(x).strip()}
    ids.add(oid)
    if run.owner_id:
        ids.add(str(run.owner_id).strip())
    ctx["mobile_notify_owner_ids"] = sorted(ids)
    run.context = ctx
    await db.commit()


@router.post("/{dispatch_id}/claim")
async def claim_task_dispatch(
    dispatch_id: str,
    background_tasks: BackgroundTasks,
    body: ClaimRequest | None = None,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    check_rate_limit(owner_id, "dispatch:claim")
    body = body or ClaimRequest()
    status, row = await svc.claim_dispatch(
        db,
        dispatch_id=dispatch_id,
        owner_id=owner_id,
        actor_label=body.actor_label,
    )
    if status == "not_found":
        raise HTTPException(status_code=404, detail="dispatch not found")
    if status == "forbidden":
        raise HTTPException(
            status_code=403,
            detail="此任务已指定给其他经办人，请用对应账号（小程序小李）领取",
        )
    if status == "not_claimable":
        raise HTTPException(status_code=409, detail="任务不可领取（状态已变更）")

    # 已关联未启动：领取时后台拉起流程（与发出一致，避免小程序 10s 超时）
    if row is not None and (row.workflow_id or "").strip() and not (row.workflow_run_task_id or "").strip():
        try:
            from app.models.workflow import TaskDispatch

            check_rate_limit(owner_id, "workflow:run")
            await _start_workflow_for_issue(
                db,
                owner_id=row.dispatcher_id,
                workflow_id=str(row.workflow_id),
                title=row.title or "",
                description=row.description or "",
                task_kind=str((row.extra or {}).get("task_kind") or ""),
                scope=str((row.extra or {}).get("issue_scope") or "one"),
                dispatch_ids=[row.id],
                notify_owner_ids=[owner_id],
                background_tasks=background_tasks,
            )
            row = await db.get(TaskDispatch, row.id)
        except Exception:  # noqa: BLE001
            # 领取成功优先；流程失败不阻断
            pass
    elif row is not None and (row.workflow_run_task_id or "").strip():
        from app.models.workflow import TaskDispatch

        await _grant_dispatch_run_visibility(
            db, task_id=str(row.workflow_run_task_id), viewer_owner_id=owner_id
        )
        row = await db.get(TaskDispatch, row.id)

    return {
        "code": 0,
        "message": "ok" if status == "claimed" else "ok (idempotent)",
        "data": svc.dispatch_to_dict(row) if row else None,
    }


@router.post("/{dispatch_id}/message")
async def post_dispatch_message(
    dispatch_id: str,
    body: DispatchMessageRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """事单会话留言 / 催办。"""
    check_rate_limit(owner_id, "dispatch:message")
    status, row = await svc.post_dispatch_message(
        db,
        dispatch_id=dispatch_id,
        owner_id=owner_id,
        text=body.text,
        actor_role=body.actor_role,
        actor_label=body.actor_label,
        kind=body.kind,
        meeting=body.meeting.model_dump() if body.meeting else None,
    )
    if status == "not_found":
        raise HTTPException(status_code=404, detail="dispatch not found")
    if status == "forbidden":
        raise HTTPException(status_code=403, detail="无权留言")
    if status == "empty":
        raise HTTPException(status_code=400, detail="留言不能为空")
    if status == "bad_meeting":
        raise HTTPException(status_code=400, detail="会议分享需提供 meeting_code 或 join_url")
    return {"code": 0, "message": "ok", "data": svc.dispatch_to_dict(row) if row else None}


async def _run_transition(
    *,
    dispatch_id: str,
    body: TransitionRequest,
    owner_id: str,
    db: AsyncSession,
    to_status: str,
    action: str,
):
    status, row = await svc.transition_dispatch(
        db,
        dispatch_id=dispatch_id,
        owner_id=owner_id,
        to_status=to_status,
        workflow_run_task_id=body.workflow_run_task_id,
        note=body.note,
        actor_label=body.actor_label,
    )
    _transition_error(status, action=action)
    return {"code": 0, "message": "ok", "data": svc.dispatch_to_dict(row) if row else None}


@router.post("/{dispatch_id}/start")
async def start_dispatch(
    dispatch_id: str,
    body: TransitionRequest | None = None,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """经办人开始办理已接收或被退回的任务。"""
    return await _run_transition(
        dispatch_id=dispatch_id,
        body=body or TransitionRequest(),
        owner_id=owner_id,
        db=db,
        to_status="in_progress",
        action="开始办理",
    )


@router.post("/{dispatch_id}/submit-review")
async def submit_dispatch_review(
    dispatch_id: str,
    body: TransitionRequest | None = None,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """经办人提交办理结果，等待派发人验收。"""
    return await _run_transition(
        dispatch_id=dispatch_id,
        body=body or TransitionRequest(),
        owner_id=owner_id,
        db=db,
        to_status="in_review",
        action="提交验收",
    )


@router.post("/{dispatch_id}/approve")
async def approve_dispatch(
    dispatch_id: str,
    body: TransitionRequest | None = None,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """派发人验收通过并完成任务。"""
    return await _run_transition(
        dispatch_id=dispatch_id,
        body=body or TransitionRequest(),
        owner_id=owner_id,
        db=db,
        to_status="done",
        action="验收通过",
    )


@router.post("/{dispatch_id}/return")
async def return_dispatch(
    dispatch_id: str,
    body: TransitionRequest | None = None,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """派发人退回任务，要求经办人修改后重新提交。"""
    return await _run_transition(
        dispatch_id=dispatch_id,
        body=body or TransitionRequest(),
        owner_id=owner_id,
        db=db,
        to_status="returned",
        action="退回修改",
    )


@router.post("/{dispatch_id}/cancel")
async def cancel_dispatch(
    dispatch_id: str,
    body: TransitionRequest | None = None,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """派发人取消尚未完成的任务。"""
    return await _run_transition(
        dispatch_id=dispatch_id,
        body=body or TransitionRequest(),
        owner_id=owner_id,
        db=db,
        to_status="cancelled",
        action="取消任务",
    )


@router.post("/{dispatch_id}/start-review")
async def start_review_dispatch(
    dispatch_id: str,
    body: TransitionRequest | None = None,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    body = body or TransitionRequest()
    status, row = await svc.transition_dispatch(
        db,
        dispatch_id=dispatch_id,
        owner_id=owner_id,
        to_status="in_review",
        workflow_run_task_id=body.workflow_run_task_id,
        note=body.note,
        actor_label=body.actor_label,
    )
    if status == "not_found":
        raise HTTPException(status_code=404, detail="dispatch not found")
    if status == "forbidden":
        raise HTTPException(status_code=403, detail="无权操作")
    if status == "invalid_transition":
        raise HTTPException(status_code=409, detail="状态机不允许此迁移")
    return {"code": 0, "message": "ok", "data": svc.dispatch_to_dict(row) if row else None}


@router.post("/{dispatch_id}/complete")
async def complete_dispatch(
    dispatch_id: str,
    body: TransitionRequest | None = None,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    body = body or TransitionRequest()
    status, row = await svc.transition_dispatch(
        db,
        dispatch_id=dispatch_id,
        owner_id=owner_id,
        to_status="done",
        workflow_run_task_id=body.workflow_run_task_id,
        note=body.note,
        actor_label=body.actor_label,
    )
    if status == "not_found":
        raise HTTPException(status_code=404, detail="dispatch not found")
    if status == "forbidden":
        raise HTTPException(status_code=403, detail="无权操作")
    if status == "invalid_transition":
        raise HTTPException(status_code=409, detail="状态机不允许此迁移")
    return {"code": 0, "message": "ok", "data": svc.dispatch_to_dict(row) if row else None}


@router.post("/{dispatch_id}/reassign")
async def reassign_task_dispatch(
    dispatch_id: str,
    body: ReassignRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    check_rate_limit(owner_id, "dispatch:reassign")
    status, row = await svc.reassign_dispatch(
        db,
        dispatch_id=dispatch_id,
        owner_id=owner_id,
        new_assignee_label=body.assignee_label,
        new_assignee_owner_id=body.assignee_owner_id,
        extend_hours=body.extend_hours,
    )
    if status == "not_found":
        raise HTTPException(status_code=404, detail="dispatch not found")
    if status == "forbidden":
        raise HTTPException(status_code=403, detail="仅派发人可改派")
    return {"code": 0, "message": "ok", "data": svc.dispatch_to_dict(row) if row else None}
