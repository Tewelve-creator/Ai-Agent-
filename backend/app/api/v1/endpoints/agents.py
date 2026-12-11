"""多 Agent 编排端点。

安全修复（H-01 / H-02）：增加鉴权依赖与速率限制，防止未授权 LLM 直触。
生产化：真实邮件/RAG 调用、LLM 规划、TaskRecord + agent_runs 双落库。
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.agents.orchestrator.graph import run_multi_agent_task
from app.core.auth import get_owner_id, require_perm
from app.core.rate_limit import check_rate_limit
from app.db.session import get_db
from app.models.common import TaskRecord
from app.services.agent_run_service import get_agent_run_detail, list_agent_runs, save_agent_run
from app.services.inquiry_demo_service import INQUIRY_DEMO_TASK, seed_inquiry_demo

router = APIRouter(dependencies=[Depends(require_perm("agent:multi"))])


class AgentTask(BaseModel):
    task: str = Field(min_length=1, description="用户任务描述")
    file_id: str | None = Field(default=None, description="可选：Excel 文件 ID，用于真实调用 Excel Agent")
    email_id: int | None = Field(default=None, description="可选：邮件 ID")

    @field_validator("task")
    @classmethod
    def clamp_task(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("任务描述不能为空")
        if len(v) > 2000:
            raise ValueError("任务描述过长（上限 2000 字符）")
        return v


@router.post("/run")
async def run_agent_task(
    body: AgentTask,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    check_rate_limit(owner_id, "agents:run")
    record = TaskRecord(
        owner_id=owner_id,
        agent="orchestrator",
        module="multi_agent",
        status="running",
        input={"task": body.task, "file_id": body.file_id, "email_id": body.email_id},
    )
    db.add(record)
    await db.commit()

    try:
        result = await run_in_threadpool(
            run_multi_agent_task,
            body.task,
            owner_id=owner_id,
            file_id=(body.file_id or "").strip() or None,
            email_id=body.email_id,
        )
        record.status = str(result.get("status") or "success")
        record.output = result.get("output") if isinstance(result.get("output"), dict) else {"result": result}
        record.artifacts = result.get("artifacts") if isinstance(result.get("artifacts"), list) else []
        record.next_action = result.get("next_action")
        record.finished_at = datetime.now(timezone.utc)
        await db.commit()

        output = result.get("output") if isinstance(result.get("output"), dict) else {}
        await save_agent_run(
            db,
            task_id=str(result.get("task_id") or ""),
            owner_id=owner_id,
            task=body.task,
            status=str(result.get("status") or "success"),
            selected_agents=output.get("selected_agents") if isinstance(output.get("selected_agents"), list) else [],
            logs=output.get("logs") if isinstance(output.get("logs"), list) else [],
            result=result,
            planner_source=str(output.get("planner_source") or "rules"),
        )
        await db.commit()
    except Exception as exc:
        record.status = "failed"
        record.error_message = str(exc)
        record.finished_at = datetime.now(timezone.utc)
        await db.commit()
        raise

    return {"code": 0, "message": "ok", "data": result}


@router.get("/runs")
async def agent_run_history(
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    data = await list_agent_runs(db, owner_id=owner_id, page=page, page_size=page_size)
    return {"code": 0, "message": "ok", "data": data}


@router.get("/runs/{task_id}")
async def agent_run_detail(
    task_id: str,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    run = await get_agent_run_detail(db, task_id=task_id, owner_id=owner_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "run_id": run.id,
            "task_id": run.task_id,
            "task": run.task,
            "status": run.status,
            "planner_source": run.planner_source,
            "selected_agents": run.selected_agents if isinstance(run.selected_agents, list) else [],
            "logs": run.logs if isinstance(run.logs, list) else [],
            "result": run.result if isinstance(run.result, dict) else {},
            "created_at": run.created_at.isoformat() if run.created_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        },
    }


class AdjudicateApplyRequest(BaseModel):
    external_draft: str | None = None
    adopt_risk_indexes: list[int] | None = None
    reject_sources: list[str] | None = Field(
        default=None, description="email|rag|excel 分源驳回列表"
    )
    sync_draft_mail: bool = True


@router.get("/adjudicate/runs")
async def adjudicate_run_list(
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(20, ge=1, le=50),
):
    """三源裁决台：多 Agent Run 列表（优先含 inquiry_synthesis）。"""
    from app.services import adjudicate_service as adj

    items = await adj.list_adjudicate_runs(db, owner_id=owner_id, limit=limit)
    return {"code": 0, "message": "ok", "data": {"items": items, "total": len(items)}}


@router.get("/adjudicate/{task_id}")
async def adjudicate_snapshot(
    task_id: str,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    from app.services import adjudicate_service as adj

    run = await get_agent_run_detail(db, task_id=task_id, owner_id=owner_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return {"code": 0, "message": "ok", "data": adj.build_adjudicate_snapshot(run)}


@router.post("/adjudicate/{task_id}/apply")
async def adjudicate_apply(
    task_id: str,
    body: AdjudicateApplyRequest,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """采纳风险改写草稿 / 分源驳回标记，并可同步草稿箱。"""
    check_rate_limit(owner_id, "agents:adjudicate")
    from app.services import adjudicate_service as adj

    try:
        data = await adj.apply_adjudication(
            db,
            task_id=task_id,
            owner_id=owner_id,
            external_draft=body.external_draft,
            adopt_risk_indexes=body.adopt_risk_indexes,
            reject_sources=body.reject_sources,
            sync_draft_mail=body.sync_draft_mail,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": 0, "message": "ok", "data": data}


@router.post("/adjudicate/{task_id}/resynth")
async def adjudicate_resynth(
    task_id: str,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """按已驳回源重新 synthesis（不再简单拼接）。"""
    check_rate_limit(owner_id, "agents:resynth")
    from app.services import adjudicate_service as adj

    try:
        data = await adj.resynthesize(db, task_id=task_id, owner_id=owner_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": 0, "message": "ok", "data": data}


@router.post("/demo/inquiry-setup")
async def setup_inquiry_demo(
    owner_id: str = Depends(get_owner_id),
    mailbox: str = Query("", description="当前登录邮箱，用于写入询价邮件 mailbox"),
):
    """一键准备「邮件+RAG+Excel」询价协同演示数据。"""
    try:
        data = await run_in_threadpool(
            seed_inquiry_demo,
            owner_id=owner_id,
            mailbox=mailbox,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "code": 0,
        "message": "ok",
        "data": {
            **data,
            "hint": "已创建询价邮件、报价知识库与销售表。填好 file_id / email_id 后点击「开始协同」。",
            "demo_task": INQUIRY_DEMO_TASK,
        },
    }
