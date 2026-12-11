"""RAG API（周生栋）：知识库 / 文档 / 检索问答 / 历史 / Agent。"""
from typing import Any, Literal
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.rag_agent import run_rag_task
from app.core.auth import get_owner_id as get_owner_scope, require_perm
from app.db.session import get_db
from app.services import rag_service

router = APIRouter(dependencies=[Depends(require_perm("agent:rag"))])


class GrantBody(BaseModel):
    member_id: str = Field(..., min_length=1, max_length=64)
    access: Literal["read", "edit"] = "read"


@router.get("/knowledge-bases/{kb_id}/members")
async def members(kb_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_scope)):
    from app.models.rag import KnowledgeGrant
    from sqlalchemy import select
    kb = await rag_service._get_kb_owned(db, kb_id, owner_id)
    if kb.owner_id != owner_id:
        raise HTTPException(status_code=403, detail="只有创建者可以管理共享成员")
    rows = (await db.execute(select(KnowledgeGrant).where(KnowledgeGrant.knowledge_base_id == kb_id))).scalars()
    return _ok({"items": [{"member_id": row.member_id, "access": row.access} for row in rows]})


@router.post("/knowledge-bases/{kb_id}/members")
async def grant_member(kb_id: str, body: GrantBody, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_scope)):
    from app.models.rag import KnowledgeGrant
    kb = await rag_service._get_kb_owned(db, kb_id, owner_id)
    if kb.owner_id != owner_id:
        raise HTTPException(status_code=403, detail="只有创建者可以授权")
    await db.merge(KnowledgeGrant(knowledge_base_id=kb_id, member_id=body.member_id.strip(), access=body.access))
    await db.commit()
    return _ok({"saved": True})


@router.delete("/knowledge-bases/{kb_id}/members/{member_id}")
async def revoke_member(kb_id: str, member_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_scope)):
    from app.models.rag import KnowledgeGrant
    kb = await rag_service._get_kb_owned(db, kb_id, owner_id)
    if kb.owner_id != owner_id:
        raise HTTPException(status_code=403, detail="只有创建者可以撤销授权")
    row = await db.get(KnowledgeGrant, (kb_id, member_id))
    if row:
        await db.delete(row)
        await db.commit()
    return _ok({"deleted": True})


class CreateKBBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    category: str = "未分类"


class UpdateKBBody(BaseModel):
    name: str | None = None
    description: str | None = None
    category: str | None = None


class RagQuery(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    knowledge_base_id: str | None = None
    knowledge_base_ids: list[str] | None = None
    document_ids: list[str] | None = None
    top_k: int = Field(5, ge=1, le=20)
    search_mode: Literal["hybrid", "bm25", "vector"] = "hybrid"
    min_score: float | None = Field(None, ge=0, le=1)
    with_answer: bool = True
    response_format: str = "default"  # default | oa_policy


class RagSearchBody(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    knowledge_base_id: str | None = None
    knowledge_base_ids: list[str] | None = None
    document_ids: list[str] | None = None
    top_k: int = Field(8, ge=1, le=20)
    search_mode: Literal["hybrid", "bm25", "vector"] = "hybrid"
    min_score: float | None = Field(None, ge=0, le=1)


class RagFeedbackBody(BaseModel):
    rating: Literal[-1, 1]
    feedback: str = Field("", max_length=500)


def _ok(data: Any) -> dict[str, Any]:
    return {"code": 0, "message": "ok", "data": data}


def _raise_rag(exc: Exception) -> None:
    if isinstance(exc, rag_service.RagError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/stats")
async def rag_stats(db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_scope)):
    try:
        return _ok(await rag_service.get_stats(db, owner_id))
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.get("/query-logs")
async def query_logs(
    knowledge_base_id: str | None = None,
    limit: int = Query(30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        items = await rag_service.list_query_logs(db, knowledge_base_id, limit, owner_id)
        return _ok({"items": items})
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.get("/knowledge-bases")
async def list_kbs(db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_scope)):
    try:
        items = await rag_service.list_knowledge_bases(db, owner_id)
        return _ok({"items": items})
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.post("/query-logs/{query_log_id}/feedback")
async def query_feedback(
    query_log_id: str,
    body: RagFeedbackBody,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        return _ok(
            await rag_service.submit_query_feedback(
                db,
                query_log_id,
                body.rating,
                body.feedback,
                owner_id,
            )
        )
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.post("/reindex-all")
async def reindex_all(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        queued = await rag_service.queue_owner_reindex(db, owner_id)
        return _ok({"queued": queued, "embedding_model": rag_service.embedding_model_name()})
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.post("/knowledge-bases")
async def create_kb(
    body: CreateKBBody,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        kb = await rag_service.create_knowledge_base(
            db, body.name, body.description, body.category, owner_id
        )
        return _ok(kb)
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.patch("/knowledge-bases/{kb_id}")
async def update_kb(
    kb_id: str,
    body: UpdateKBBody,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        kb = await rag_service.update_knowledge_base(
            db,
            kb_id,
            name=body.name,
            description=body.description,
            category=body.category,
            owner_id=owner_id,
        )
        return _ok(kb)
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.delete("/knowledge-bases/{kb_id}")
async def delete_kb(kb_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_scope)):
    try:
        await rag_service.delete_knowledge_base(db, kb_id, owner_id)
        return _ok({"deleted": kb_id})
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.get("/knowledge-bases/{kb_id}/documents")
async def list_docs(kb_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_scope)):
    try:
        items = await rag_service.list_documents(db, kb_id, owner_id)
        return _ok({"items": items})
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.post("/knowledge-bases/{kb_id}/documents")
async def upload_doc(
    kb_id: str,
    file: UploadFile = File(...),
    background: bool = Query(False, description="大文件后台异步入库"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        filename = file.filename or "upload.bin"
        if Path(filename).suffix.lower() not in rag_service.SUPPORTED_RAG_SUFFIXES:
            raise rag_service.RagError("不支持的文件类型，请上传 PDF / DOCX / XLSX / TXT / MD / CSV")
        max_bytes = max(1, rag_service.settings.rag_max_upload_mb) * 1024 * 1024
        data = bytearray()
        while chunk := await file.read(1024 * 1024):
            data.extend(chunk)
            if len(data) > max_bytes:
                raise rag_service.RagError(f"文件超过 {rag_service.settings.rag_max_upload_mb}MB 上限")
        if not data:
            raise rag_service.RagError("空文件")
        threshold = max(1, rag_service.settings.rag_background_threshold_mb) * 1024 * 1024
        use_bg = background or len(data) > threshold
        result = await rag_service.upload_and_ingest(
            db, kb_id, filename, bytes(data), owner_id, background=use_bg
        )
        return _ok(result)
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.get("/documents/{document_id}")
async def document_detail(
    document_id: str,
    focus_chunk: str | None = None,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        return _ok(await rag_service.get_document_detail(db, document_id, owner_id=owner_id, focus_chunk=focus_chunk))
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.delete("/documents/{document_id}")
async def delete_doc(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        await rag_service.delete_document(db, document_id, owner_id)
        return _ok({"deleted": document_id})
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.post("/documents/{document_id}/reindex")
async def reindex_doc(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        return _ok(await rag_service.reindex_document(db, document_id, owner_id))
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.post("/documents/{document_id}/retry")
async def retry_doc(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        return _ok(await rag_service.retry_document(db, document_id, owner_id))
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.post("/search")
async def search_only(body: RagSearchBody, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_scope)):
    try:
        data = await rag_service.retrieve(
            db,
            body.question,
            knowledge_base_id=body.knowledge_base_id,
            knowledge_base_ids=body.knowledge_base_ids,
            document_ids=body.document_ids,
            top_k=body.top_k,
            search_mode=body.search_mode,
            min_score=body.min_score,
            owner_id=owner_id,
        )
        return _ok(data)
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.post("/query")
async def query_rag_endpoint(
    body: RagQuery,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    try:
        data = await rag_service.query_rag(
            db,
            question=body.question,
            knowledge_base_id=body.knowledge_base_id,
            knowledge_base_ids=body.knowledge_base_ids,
            document_ids=body.document_ids,
            top_k=body.top_k,
            search_mode=body.search_mode,
            min_score=body.min_score,
            with_answer=body.with_answer,
            owner_id=owner_id,
            response_format=body.response_format,
        )
        return _ok(data)
    except Exception as exc:  # noqa: BLE001
        _raise_rag(exc)


@router.post("/query/stream")
async def query_rag_stream_endpoint(
    body: RagQuery,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_scope),
):
    async def gen():
        async for chunk in rag_service.query_rag_stream(
            db,
            body.question,
            knowledge_base_id=body.knowledge_base_id,
            knowledge_base_ids=body.knowledge_base_ids,
            document_ids=body.document_ids,
            top_k=body.top_k,
            search_mode=body.search_mode,
            min_score=body.min_score,
            with_answer=body.with_answer,
            owner_id=owner_id,
            response_format=body.response_format,
        ):
            yield chunk

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.post("/agent")
async def agent(payload: dict[str, Any], db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_scope)):
    task_id = payload.get("task_id") or f"task_{uuid4().hex[:10]}"
    params = dict(payload.get("params") or {})
    # Scope is always derived from the authenticated ticket, never from input.
    params["owner_id"] = owner_id
    result = await run_rag_task(
        db,
        task_id=task_id,
        action=str(payload.get("action", "query")),
        params=params,
    )
    return result
