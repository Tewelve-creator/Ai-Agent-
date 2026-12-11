"""浏览器 Agent API（周生栋）。

完整检索/抓取/调研实现保留自 HEAD；并接入团队 get_owner_id 鉴权钩子。
"""
import asyncio
from time import time
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.browser_agent import get_stats, run_browser_task
from app.core.auth import get_owner_id, require_perm
from app.db.session import SessionLocal, get_db
from app.models.browser import BrowserRun
from app.schemas.common import TaskResult

router = APIRouter(dependencies=[Depends(require_perm("agent:browser"))])


class SavePageBody(BaseModel):
    knowledge_base_id: str
    title: str = Field(..., min_length=1, max_length=200)
    url: str = Field(..., max_length=2048)
    content: str = Field(..., min_length=1, max_length=20000)


@router.post("/save-to-knowledge-base")
async def save_to_knowledge_base(body: SavePageBody, db: AsyncSession = Depends(get_db),
                                 owner_id: str = Depends(get_owner_id),
                                 _: str = Depends(require_perm("agent:rag"))):
    from app.services import rag_service
    from urllib.parse import urlparse
    import re
    if urlparse(body.url).scheme not in {"http", "https"}:
        raise HTTPException(status_code=400, detail="来源必须为 HTTP(S) 地址")
    filename = re.sub(r'[\\/:*?"<>|]', '_', body.title)[:120] + '.md'
    content = f"# {body.title}\n\n来源：{body.url}\n\n{body.content}"
    try:
        result = await rag_service.upload_and_ingest(db, body.knowledge_base_id, filename,
                                                    content.encode('utf-8'), owner_id, background=True)
    except rag_service.RagError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": 0, "message": "已进入入库队列", "data": result}


@router.get("/history/{task_id}")
async def history_detail(task_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    row = (await db.execute(select(BrowserRun).where(BrowserRun.task_id == task_id,
                        BrowserRun.owner_id == owner_id).order_by(BrowserRun.created_at.desc()).limit(1))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="历史任务不存在")
    return {"code": 0, "message": "ok", "data": {"action": row.action, "query": row.query,
            "url": row.url, "status": row.status, "result": row.result, "error": row.error_message}}

_RESEARCH_TASKS: dict[str, dict[str, Any]] = {}
_RESEARCH_TASKS_LOCK = asyncio.Lock()


class BrowserSearchBody(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)
    max_results: int = Field(8, ge=1, le=20)


class BrowserFetchBody(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    max_chars: int = Field(6000, ge=500, le=20000)


class BrowserResearchBody(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)
    max_results: int = Field(6, ge=1, le=20)
    fetch_top: int = Field(3, ge=1, le=8)


def _wrap(result: TaskResult) -> dict[str, Any]:
    if result.status != "success":
        detail = str(result.output.get("error", "浏览器任务失败"))
        input_errors = ("缺少", "未知 action", "仅支持", "不允许", "URL 过长", "域名解析失败")
        status_code = 400 if any(marker in detail for marker in input_errors) else 502
        raise HTTPException(status_code=status_code, detail=detail)
    return {"code": 0, "message": "ok", "data": result.output}


async def _persist_run(
    db: AsyncSession,
    result: TaskResult,
    *,
    action: str,
    query: str = "",
    url: str = "",
    owner_id: str = "",
) -> None:
    try:
        existing = (await db.execute(select(BrowserRun).where(BrowserRun.task_id == result.task_id,
                   BrowserRun.owner_id == owner_id).limit(1))).scalar_one_or_none()
        if existing:
            existing.status = result.status
            existing.result = result.output
            existing.error_message = str((result.output or {}).get("error") or "")
            existing.latency_ms = int((result.output or {}).get("latency_ms") or 0)
            await db.commit()
            return
        db.add(
            BrowserRun(
                task_id=result.task_id,
                action=action,
                query=query,
                url=url,
                status=result.status,
                result=result.output if isinstance(result.output, dict) else {"raw": result.output},
                latency_ms=int((result.output or {}).get("latency_ms") or 0),
                error_message=str((result.output or {}).get("error") or ""),
                owner_id=owner_id or "",
            )
        )
        await db.commit()
    except Exception:  # noqa: BLE001
        await db.rollback()


def _public_task(job: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in job.items() if key not in {"owner_id", "_task"}}


async def _run_research_task(task_id: str, body: BrowserResearchBody) -> None:
    job = _RESEARCH_TASKS[task_id]
    job.update(status="running", progress=15, message="正在检索并抓取网页")
    try:
        result = await run_browser_task(
            task_id,
            action="research",
            params={"query": body.query, "max_results": body.max_results, "fetch_top": body.fetch_top},
        )
        async with SessionLocal() as db:
            await _persist_run(db, result, action="research", query=body.query, owner_id=job["owner_id"])
        if result.status == "success":
            job.update(status="completed", progress=100, message="研究任务已完成", result=result.output, finished_at=time())
        else:
            job.update(status="failed", progress=100, message=str(result.output.get("error") or "研究任务失败"), finished_at=time())
    except asyncio.CancelledError:
        job.update(status="cancelled", progress=100, message="任务已取消", finished_at=time())
        raise
    except Exception as exc:  # noqa: BLE001
        job.update(status="failed", progress=100, message=str(exc), finished_at=time())


@router.get("")
async def index(owner_id: str = Depends(get_owner_id)):
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "module": "浏览器 Agent",
            "owner": "周生栋",
            "status": "ready",
            "actions": ["search", "fetch", "research", "stats"],
            "endpoints": ["POST /api/v1/browser/search", "POST /api/v1/browser/fetch", "POST /api/v1/browser/research"],
            "requester": owner_id,
        },
    }


@router.get("/stats")
async def stats(db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    mem = get_stats()
    stmt = select(BrowserRun).order_by(BrowserRun.created_at.desc()).limit(20)
    if owner_id:
        stmt = stmt.where(BrowserRun.owner_id == owner_id)
    rows = await db.execute(stmt)
    history_rows = list(rows.scalars().all())
    from sqlalchemy import func

    async def _count(action: str) -> int:
        q = select(func.count()).select_from(BrowserRun).where(BrowserRun.action == action)
        if owner_id:
            q = q.where(BrowserRun.owner_id == owner_id)
        return int((await db.execute(q)).scalar_one() or 0)

    total_search = await _count("search")
    total_fetch = await _count("fetch")
    total_research = await _count("research")
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "search_count": total_search,
            "fetch_count": total_fetch,
            "research_count": total_research,
            "last_latency_ms": history_rows[0].latency_ms if history_rows else 0,
            "status": mem.get("status", "online"),
            "playwright_available": mem.get("playwright_available", False),
            "playwright_enabled": mem.get("playwright_enabled", False),
            "requester": owner_id,
            "history": [
                {
                    "task_id": r.task_id or r.id,
                    "action": r.action,
                    "query": r.query or r.url,
                    "status": r.status,
                    "latency_ms": r.latency_ms,
                }
                for r in history_rows[:10]
            ],
        },
    }


@router.post("/search")
async def search(
    body: BrowserSearchBody,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    _ = owner_id
    result = await run_browser_task(
        None,
        action="search",
        params={"query": body.query, "max_results": body.max_results},
    )
    await _persist_run(db, result, action="search", query=body.query, owner_id=owner_id)
    return _wrap(result)


@router.post("/fetch")
async def fetch(
    body: BrowserFetchBody,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    _ = owner_id
    result = await run_browser_task(
        None,
        action="fetch",
        params={"url": body.url, "max_chars": body.max_chars},
    )
    await _persist_run(db, result, action="fetch", url=body.url, owner_id=owner_id)
    return _wrap(result)


@router.post("/research")
async def research(
    body: BrowserResearchBody,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    _ = owner_id
    result = await run_browser_task(
        None,
        action="research",
        params={
            "query": body.query,
            "max_results": body.max_results,
            "fetch_top": body.fetch_top,
        },
    )
    await _persist_run(db, result, action="research", query=body.query, owner_id=owner_id)
    return _wrap(result)


@router.post("/research/tasks")
async def create_research_task(body: BrowserResearchBody, owner_id: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    if sum(1 for j in _RESEARCH_TASKS.values() if j["owner_id"] == owner_id and j["status"] in {"queued", "running"}) >= 3:
        raise HTTPException(status_code=429, detail="已有三个研究任务运行中，请完成或取消后再试")
    task_id = f"research_{uuid4().hex[:12]}"
    job: dict[str, Any] = {
        "task_id": task_id, "owner_id": owner_id, "query": body.query,
        "status": "queued", "progress": 0, "message": "任务已进入队列",
        "created_at": time(), "result": None,
    }
    db.add(BrowserRun(task_id=task_id, action="research", query=body.query, owner_id=owner_id,
                      status="queued", result={"max_results": body.max_results, "fetch_top": body.fetch_top}))
    await db.commit()
    async with _RESEARCH_TASKS_LOCK:
        finished = [key for key, value in _RESEARCH_TASKS.items() if value["status"] in {"completed", "failed", "cancelled"}]
        for stale_id in finished[:-100]:
            _RESEARCH_TASKS.pop(stale_id, None)
        _RESEARCH_TASKS[task_id] = job
        job["_task"] = asyncio.create_task(_run_research_task(task_id, body))
    return {"code": 0, "message": "ok", "data": _public_task(job)}


@router.get("/research/tasks/{task_id}")
async def get_research_task(task_id: str, owner_id: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    job = _RESEARCH_TASKS.get(task_id)
    if not job:
        row = (await db.execute(select(BrowserRun).where(BrowserRun.task_id == task_id,
            BrowserRun.owner_id == owner_id).order_by(BrowserRun.created_at.desc()).limit(1))).scalar_one_or_none()
        if row:
            complete = row.status == "success"
            return {"code": 0, "message": "ok", "data": {"task_id": task_id, "query": row.query,
                "status": "completed" if complete else "failed", "progress": 100,
                "message": "已恢复研究结果" if complete else "任务已中断或失败，请恢复参数后重试",
                "result": row.result if complete else None}}
    if not job or job["owner_id"] != owner_id:
        raise HTTPException(status_code=404, detail="研究任务不存在")
    return {"code": 0, "message": "ok", "data": _public_task(job)}


@router.delete("/research/tasks/{task_id}")
async def cancel_research_task(task_id: str, owner_id: str = Depends(get_owner_id)):
    job = _RESEARCH_TASKS.get(task_id)
    if not job or job["owner_id"] != owner_id:
        raise HTTPException(status_code=404, detail="研究任务不存在")
    if job["status"] in {"queued", "running"}:
        task = job.get("_task")
        if task:
            task.cancel()
        job.update(status="cancelled", progress=100, message="任务已取消", finished_at=time())
    return {"code": 0, "message": "ok", "data": _public_task(job)}


@router.post("/agent")
async def agent(
    payload: dict[str, Any],
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    _ = owner_id
    task_id = payload.get("task_id") or f"task_{uuid4().hex[:10]}"
    action = str(payload.get("action", "search"))
    params = payload.get("params") or {}
    result = await run_browser_task(task_id, action=action, params=params)
    await _persist_run(
        db,
        result,
        action=action if action in {"search", "fetch", "research"} else "search",
        query=str(params.get("query") or params.get("question") or ""),
        url=str(params.get("url") or ""),
        owner_id=owner_id,
    )
    return result
