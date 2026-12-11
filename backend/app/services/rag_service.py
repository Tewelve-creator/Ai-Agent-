"""RAG 业务服务（周生栋负责）。

流水线：上传 → 解析(DOCX/PDF/XLSX…) → 分块 → Embedding → 混合检索 → 带引用回答
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import logging
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator
from uuid import uuid4

import fitz  # pymupdf
from rank_bm25 import BM25Okapi
from sqlalchemy import delete, func, select, text, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload, aliased

from app.core.config import settings
from app.models.rag import EMBEDDING_DIM, Chunk, Document, KnowledgeBase, KnowledgeGrant
from app.models.rag_log import RagQueryLog
from app.services.minio_storage import delete_file, load_file, save_file
from app.services.graphrag import entity_overlap_score, extract_entities

logger = logging.getLogger(__name__)

_WEB_HINTS = ("最新", "今天", "新闻", "股价", "天气", "联网", "搜索", "网上", "实时")
SUPPORTED_RAG_SUFFIXES = {".pdf", ".docx", ".xlsx", ".xlsm", ".txt", ".md", ".markdown", ".csv"}
_LOCAL_EMBED_MODEL: Any | None = None
_LOCAL_EMBED_MODEL_NAME = ""
_LOCAL_EMBED_LOCK = threading.Lock()


class RagError(Exception):
    """RAG 业务异常。"""


def redact_sensitive_text(value: str) -> str:
    """用于审计日志的基础脱敏，不改变实际检索与回答内容。"""
    text_value = value or ""
    text_value = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "1**********", text_value)
    text_value = re.sub(
        r"(?i)\b[A-Z0-9._%+-]+@([A-Z0-9.-]+\.[A-Z]{2,})\b",
        r"***@\1",
        text_value,
    )
    text_value = re.sub(r"(?<!\d)\d{6}(?:19|20)\d{2}\d{2}\d{2}\d{3}[\dXx](?!\d)", "******************", text_value)
    return text_value


# ---------- 文本处理 ----------

def _tokenize(text: str) -> list[str]:
    """中英文混合分词。

    中文同时保留单字与 2/3-gram，兼顾短词精确匹配和未知词召回；
    英文保留完整词。这比原来的逐字 BM25 更适合企业中文文档。
    """
    tokens: list[str] = []
    for segment in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9_+.-]+", (text or "").lower()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", segment):
            tokens.extend(segment)
            for width in (2, 3):
                tokens.extend(segment[i : i + width] for i in range(max(0, len(segment) - width + 1)))
        elif segment.strip("+.-"):
            tokens.append(segment.strip("+.-"))
    return tokens


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 80) -> list[str]:
    """按段落/句子边界分块，超长单元才硬切。"""
    value = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not value:
        return []
    chunk_size = max(200, int(chunk_size))
    overlap = max(0, min(int(overlap), chunk_size // 3))
    if len(value) <= chunk_size:
        return [re.sub(r"[ \t]+", " ", value)]

    units: list[str] = []
    for paragraph in re.split(r"\n{2,}|\n(?=\s*(?:#{1,6}\s|\d+[.、]|[一-鿿]{1,12}[:：]))", value):
        paragraph = re.sub(r"[ \t]+", " ", paragraph).strip()
        if not paragraph:
            continue
        sentences = re.split(r"(?<=[。！？；.!?;])\s*", paragraph)
        units.extend(sentence.strip() for sentence in sentences if sentence.strip())

    chunks: list[str] = []
    current = ""
    for unit in units:
        if len(unit) > chunk_size:
            if current:
                chunks.append(current.strip())
                current = ""
            start = 0
            while start < len(unit):
                piece = unit[start : start + chunk_size].strip()
                if piece:
                    chunks.append(piece)
                if start + chunk_size >= len(unit):
                    break
                start += chunk_size - overlap
            continue
        candidate = f"{current}\n{unit}".strip() if current else unit
        if len(candidate) <= chunk_size:
            current = candidate
            continue
        if current:
            chunks.append(current.strip())
            prefix = current[-overlap:].strip() if overlap else ""
            combined = f"{prefix}\n{unit}".strip() if prefix else unit
            current = combined if len(combined) <= chunk_size else unit
    if current:
        chunks.append(current.strip())
    return chunks


def _chunk_segments(segments: list[dict[str, Any]], chunk_size: int = 700, overlap: int = 100) -> list[dict[str, Any]]:
    """带页码/来源元数据的分块。"""
    out: list[dict[str, Any]] = []
    for seg in segments:
        for piece in chunk_text(seg.get("text") or "", chunk_size, overlap):
            meta = {k: v for k, v in seg.items() if k != "text"}
            out.append({"text": piece, **meta})
    return out


def parse_document_with_meta(path: Path) -> tuple[str, list[dict[str, Any]]]:
    """解析文档，返回全文与带来源的分段列表。"""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        doc = fitz.open(path)
        segments: list[dict[str, Any]] = []
        for i, page in enumerate(doc, start=1):
            t = (page.get_text("text") or "").strip()
            if t:
                segments.append({"text": t, "page": i, "source_type": "pdf"})
        doc.close()
        return "\n".join(s["text"] for s in segments), segments
    if suffix in {".txt", ".md", ".markdown", ".csv"}:
        t = path.read_text(encoding="utf-8", errors="ignore")
        return t, [{"text": t, "source_type": suffix.lstrip(".")}]
    if suffix == ".docx":
        from docx import Document as DocxDocument

        docx = DocxDocument(path)
        parts = [p.text.strip() for p in docx.paragraphs if p.text.strip()]
        t = "\n".join(parts)
        return t, [{"text": t, "source_type": "docx"}]
    if suffix in {".xlsx", ".xlsm"}:
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        segments: list[dict[str, Any]] = []
        for sheet in wb.worksheets:
            rows: list[str] = []
            for row in sheet.iter_rows(values_only=True):
                cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                segments.append({"text": "\n".join(rows), "sheet": sheet.title, "source_type": "xlsx"})
        wb.close()
        full = "\n\n".join(s["text"] for s in segments)
        return full, segments or [{"text": "", "source_type": "xlsx"}]
    raise RagError(f"暂不支持的文件类型: {suffix}，请上传 PDF / DOCX / XLSX / TXT / MD")


def local_embed(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    vec = [0.0] * dim
    tokens = _tokenize(text)
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _embedding_api_configured() -> bool:
    return bool(settings.embedding_model and (settings.embedding_api_key or settings.llm_api_key))


def embedding_backend_name() -> str:
    requested = str(settings.rag_embedding_backend or "local_model").strip().lower()
    if requested == "api":
        return "api" if _embedding_api_configured() else "local_hash"
    if requested == "local_hash":
        return "local_hash"
    if importlib.util.find_spec("sentence_transformers") is not None:
        return "local_model"
    return "local_hash"


def embedding_api_enabled() -> bool:
    return embedding_backend_name() == "api"


def embedding_semantic_enabled() -> bool:
    return embedding_backend_name() in {"api", "local_model"}


def embedding_model_name() -> str:
    backend = embedding_backend_name()
    if backend == "api":
        return str(settings.embedding_model or "")
    if backend == "local_model":
        return str(settings.rag_embedding_local_model or "intfloat/multilingual-e5-small")
    return "local-hash-384"


def _default_retrieval_thresholds() -> dict[str, float]:
    """local_hash 模式下向量分偏低，沿用 0.5 阈值会导致 TopK 永远只有 1~2 条。"""
    if embedding_semantic_enabled():
        return {
            "bm25": float(settings.rag_min_score_bm25),
            "vector": float(settings.rag_min_score_vector),
            "hybrid": float(settings.rag_min_score_hybrid),
        }
    return {
        "bm25": min(float(settings.rag_min_score_bm25), 0.18),
        "vector": min(float(settings.rag_min_score_vector), 0.30),
        "hybrid": min(float(settings.rag_min_score_hybrid), 0.35),
    }


def _get_local_embedding_model() -> Any:
    global _LOCAL_EMBED_MODEL, _LOCAL_EMBED_MODEL_NAME
    model_name = str(settings.rag_embedding_local_model or "intfloat/multilingual-e5-small").strip()
    with _LOCAL_EMBED_LOCK:
        if _LOCAL_EMBED_MODEL is None or _LOCAL_EMBED_MODEL_NAME != model_name:
            cache_dir = (settings.rag_embedding_cache_dir or "").strip() or None
            if cache_dir:
                cache_path = Path(cache_dir).expanduser().resolve()
                cache_path.mkdir(parents=True, exist_ok=True)
                # 必须在导入 Hugging Face 相关包前设置，避免辅助文件回写用户 C 盘缓存。
                os.environ["HF_HOME"] = str(cache_path.parent if cache_path.name.lower() == "hub" else cache_path)
                os.environ["HF_HUB_CACHE"] = str(cache_path)
                os.environ["SENTENCE_TRANSFORMERS_HOME"] = str(cache_path)
            # 国内网络优先走镜像，避免首次加载模型长时间卡住。
            os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
            from sentence_transformers import SentenceTransformer

            logger.info("正在加载本地 Embedding 模型: %s", model_name)
            model = SentenceTransformer(
                model_name,
                device=settings.rag_embedding_device or "cpu",
                cache_folder=cache_dir,
            )
            dimension_getter = getattr(model, "get_embedding_dimension", model.get_sentence_embedding_dimension)
            dimension = int(dimension_getter() or 0)
            if dimension != EMBEDDING_DIM:
                raise RagError(f"本地 Embedding 维度为 {dimension}，数据库要求 {EMBEDDING_DIM} 维")
            _LOCAL_EMBED_MODEL = model
            _LOCAL_EMBED_MODEL_NAME = model_name
    return _LOCAL_EMBED_MODEL


def _encode_local_model(texts: list[str], *, query: bool) -> list[list[float]]:
    model = _get_local_embedding_model()
    prefix = "query: " if query else "passage: "
    prepared = [prefix + (text or "").strip() for text in texts]
    vectors = model.encode(
        prepared,
        batch_size=max(1, int(settings.rag_embedding_batch_size)),
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )
    return [vector.astype(float).tolist() for vector in vectors]


async def _try_local_model_embed(texts: list[str], *, query: bool) -> list[list[float]] | None:
    try:
        return await asyncio.to_thread(_encode_local_model, texts, query=query)
    except Exception as exc:  # noqa: BLE001
        logger.warning("本地 Embedding 失败: %s", exc)
        return None


async def embed_texts(texts: list[str]) -> list[list[float]]:
    backend = embedding_backend_name()
    if backend == "api":
        vectors = await try_api_embed(texts)
        if vectors is None:
            raise RagError("Embedding API 调用失败，已停止入库，避免写入错误向量")
    elif backend == "local_model":
        vectors = await _try_local_model_embed(texts, query=False)
        if vectors is None:
            raise RagError("本地 Embedding 模型不可用，已停止入库；如需轻量模式请显式配置 local_hash")
    else:
        return [local_embed(t) for t in texts]
    if not vectors or any(len(emb) != EMBEDDING_DIM for emb in vectors):
        actual = len(vectors[0]) if vectors else 0
        raise RagError(f"Embedding 维度不匹配：期望 {EMBEDDING_DIM}，实际 {actual}")
    return vectors


async def embed_query(text: str) -> list[float]:
    backend = embedding_backend_name()
    if backend == "local_model":
        vecs = await _try_local_model_embed([text], query=True)
        if not vecs:
            raise RagError("本地 Embedding 模型不可用，无法执行语义检索")
        return vecs[0]
    return (await embed_texts([text]))[0]


async def try_api_embed(texts: list[str]) -> list[list[float]] | None:
    api_key = settings.embedding_api_key or settings.llm_api_key
    base_url = settings.embedding_base_url or settings.llm_base_url
    if not api_key or not settings.embedding_model:
        return None
    try:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=api_key, base_url=base_url or None)
        resp = await client.embeddings.create(model=settings.embedding_model, input=texts)
        return [item.embedding for item in resp.data]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Embedding API 失败: %s", exc)
        return None


def _owner_kb_filter(owner_id: str):
    if not owner_id:
        return None
    return or_(KnowledgeBase.owner_id == owner_id, KnowledgeBase.id.in_(
        select(KnowledgeGrant.knowledge_base_id).where(KnowledgeGrant.member_id == owner_id)))


async def _get_kb_owned(db: AsyncSession, kb_id: str, owner_id: str = "", *, write: bool = False) -> KnowledgeBase:
    kb = await db.get(KnowledgeBase, kb_id)
    if not kb:
        raise RagError(f"知识库不存在: {kb_id}")
    if owner_id and kb.owner_id != owner_id:
        grant = await db.get(KnowledgeGrant, (kb_id, owner_id))
        if grant is None or (write and grant.access != "edit"):
            raise RagError("无权访问或编辑该知识库")
    return kb


async def _get_doc_owned(db: AsyncSession, doc_id: str, owner_id: str = "", *, write: bool = False) -> Document:
    doc = await db.get(Document, doc_id)
    if not doc:
        raise RagError(f"文档不存在: {doc_id}")
    if owner_id:
        await _get_kb_owned(db, doc.knowledge_base_id, owner_id, write=write)
    return doc


def _resolve_kb_ids(
    knowledge_base_id: str | None,
    knowledge_base_ids: list[str] | None,
) -> list[str] | None:
    if knowledge_base_ids:
        return [x for x in knowledge_base_ids if x]
    if knowledge_base_id:
        return [knowledge_base_id]
    return None


# ---------- 知识库 CRUD ----------

async def create_knowledge_base(
    db: AsyncSession,
    name: str,
    description: str = "",
    category: str = "未分类",
    owner_id: str = "",
) -> dict[str, Any]:
    kb = KnowledgeBase(
        name=name.strip(),
        description=description or "",
        category=(category or "未分类").strip() or "未分类",
        owner_id=owner_id or "",
    )
    db.add(kb)
    await db.commit()
    await db.refresh(kb)
    return _kb_dict(kb, doc_count=0)


async def update_knowledge_base(
    db: AsyncSession,
    kb_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    category: str | None = None,
    owner_id: str = "",
) -> dict[str, Any]:
    kb = await _get_kb_owned(db, kb_id, owner_id, write=True)
    if name is not None:
        kb.name = name.strip()
    if description is not None:
        kb.description = description
    if category is not None:
        kb.category = category.strip() or "未分类"
    await db.commit()
    await db.refresh(kb)
    result = await db.execute(select(func.count()).select_from(Document).where(Document.knowledge_base_id == kb_id))
    return _kb_dict(kb, doc_count=int(result.scalar_one()))


async def list_knowledge_bases(db: AsyncSession, owner_id: str = "") -> list[dict[str, Any]]:
    stmt = select(KnowledgeBase).options(selectinload(KnowledgeBase.documents)).order_by(KnowledgeBase.created_at.desc())
    filt = _owner_kb_filter(owner_id)
    if filt is not None:
        stmt = stmt.where(filt)
    rows = (await db.execute(stmt)).scalars().all()
    return [_kb_dict(kb, doc_count=len(kb.documents)) for kb in rows]


async def delete_knowledge_base(db: AsyncSession, kb_id: str, owner_id: str = "") -> None:
    kb = await _get_kb_owned(db, kb_id, owner_id)
    if owner_id and kb.owner_id != owner_id:
        raise RagError("只有创建者可以删除知识库")
    await db.execute(delete(KnowledgeGrant).where(KnowledgeGrant.knowledge_base_id == kb_id))
    documents = list(
        (await db.execute(select(Document).where(Document.knowledge_base_id == kb.id))).scalars().all()
    )
    await db.delete(kb)
    await db.commit()
    for document in documents:
        delete_file(document.file_id, document.object_name)


def _kb_dict(kb: KnowledgeBase, doc_count: int = 0) -> dict[str, Any]:
    return {
        "id": kb.id,
        "name": kb.name,
        "description": kb.description,
        "category": getattr(kb, "category", None) or "未分类",
        "owner_id": getattr(kb, "owner_id", None) or "",
        "document_count": doc_count,
        "created_at": kb.created_at.isoformat() if kb.created_at else None,
    }


async def get_stats(db: AsyncSession, owner_id: str = "") -> dict[str, Any]:
    kb_stmt = select(KnowledgeBase)
    filt = _owner_kb_filter(owner_id)
    if filt is not None:
        kb_stmt = kb_stmt.where(filt)
    kbs = list((await db.execute(kb_stmt.options(selectinload(KnowledgeBase.documents)))).scalars().all())
    kb_ids = [kb.id for kb in kbs]

    doc_stmt = select(Document)
    if kb_ids:
        doc_stmt = doc_stmt.where(Document.knowledge_base_id.in_(kb_ids))
    elif owner_id:
        doc_stmt = doc_stmt.where(Document.id == "__none__")
    docs = list((await db.execute(doc_stmt)).scalars().all())
    doc_ids = [d.id for d in docs]

    chunk_count = 0
    if doc_ids:
        chunk_count = (
            await db.execute(select(func.count()).select_from(Chunk).where(Chunk.document_id.in_(doc_ids)))
        ).scalar_one()

    ready_docs = sum(1 for d in docs if d.status == "ready")
    failed_docs = sum(1 for d in docs if d.status == "failed")
    doc_count = len(docs)
    avg_chunk = (
        await db.execute(select(func.avg(Chunk.token_count)).select_from(Chunk).where(Chunk.document_id.in_(doc_ids)))
    ).scalar_one() if doc_ids else 0

    kb_breakdown = [
        {"id": kb.id, "name": kb.name, "category": kb.category or "未分类", "document_count": len(kb.documents)}
        for kb in kbs
    ]
    parse_ratio = round((ready_docs / doc_count) * 100, 1) if doc_count else 0.0
    indexed_docs = sum(1 for d in docs if d.chunk_count > 0 and d.status == "ready")
    index_coverage = round((indexed_docs / doc_count) * 100, 1) if doc_count else 0.0

    log_stmt = select(func.count()).select_from(RagQueryLog)
    if owner_id:
        log_stmt = log_stmt.where(RagQueryLog.owner_id == owner_id)
    log_total = (await db.execute(log_stmt)).scalar_one()
    log_hit_stmt = select(func.count()).select_from(RagQueryLog).where(RagQueryLog.hit.is_(True))
    if owner_id:
        log_hit_stmt = log_hit_stmt.where(RagQueryLog.owner_id == owner_id)
    log_hit = (await db.execute(log_hit_stmt)).scalar_one()
    hit_rate = round((log_hit / log_total) * 100, 1) if log_total else 0.0

    entity_nodes = sum(len((d.extra or {}).get("entities") or []) for d in docs)
    graph_docs = sum(1 for d in docs if (d.extra or {}).get("graphrag"))
    graphrag_progress = round((graph_docs / doc_count) * 100, 1) if doc_count else 0.0
    current_embedding_model = embedding_model_name()
    reindex_required = sum(
        1
        for d in docs
        if d.status == "ready" and (d.extra or {}).get("embedding_model") != current_embedding_model
    )

    return {
        "knowledge_base_count": len(kbs),
        "document_count": doc_count,
        "vector_count": chunk_count,
        "hit_rate": hit_rate,
        "query_count": log_total,
        "ready_documents": ready_docs,
        "failed_documents": failed_docs,
        "parse_progress": parse_ratio,
        "embed_progress": parse_ratio,
        "graphrag_progress": graphrag_progress,
        "entity_nodes": entity_nodes,
        "avg_chunk_length": int(avg_chunk or 0),
        "index_coverage": index_coverage,
        "knowledge_bases": kb_breakdown,
        "embedding_api_enabled": embedding_api_enabled(),
        "embedding_semantic_enabled": embedding_semantic_enabled(),
        "embedding_backend": embedding_backend_name(),
        "embedding_model": current_embedding_model,
        "reindex_required": reindex_required,
        "retrieval_profile": "semantic" if embedding_semantic_enabled() else "lexical_enhanced",
        "llm_enabled": bool(settings.llm_api_key and settings.llm_model),
        "llm_model": settings.llm_model or "",
    }


# ---------- 文档入库 ----------

async def ingest_document(db: AsyncSession, document_id: str) -> dict[str, Any]:
    doc = await db.get(Document, document_id)
    if not doc:
        raise RagError(f"文档不存在: {document_id}")

    await db.execute(delete(Chunk).where(Chunk.document_id == document_id))

    path = load_file(doc.file_id, prefix="rag")
    doc.status = "processing"
    doc.error_message = ""
    doc.extra = {**(doc.extra or {}), "stage": "解析文档"}
    await db.commit()

    try:
        _full, segments = await asyncio.to_thread(parse_document_with_meta, path)
        pieces = _chunk_segments(
            segments,
            chunk_size=settings.rag_chunk_size,
            overlap=settings.rag_chunk_overlap,
        )
        if not pieces or not any(p.get("text") for p in pieces):
            raise RagError("文档解析后无有效文本")

        texts = [p["text"] for p in pieces]
        doc.extra = {**(doc.extra or {}), "stage": "建立检索索引"}
        await db.commit()
        vectors = await embed_texts(texts)
        chunk_rows: list[Chunk] = []
        all_entities: set[str] = set()
        for i, (piece, emb) in enumerate(zip(pieces, vectors, strict=False)):
            extra = {k: v for k, v in piece.items() if k != "text"}
            ents = extract_entities(piece["text"])
            extra["entities"] = ents
            all_entities.update(ents)
            chunk_rows.append(
                Chunk(
                    document_id=doc.id,
                    knowledge_base_id=doc.knowledge_base_id,
                    chunk_index=i,
                    content=piece["text"],
                    token_count=len(_tokenize(piece["text"])),
                    embedding=emb,
                    extra=extra,
                )
            )
        db.add_all(chunk_rows)
        doc.chunk_count = len(chunk_rows)
        doc.extra = {
            **(doc.extra or {}),
            "graphrag": True,
            "entities": list(all_entities)[:80],
            "entity_count": len(all_entities),
            "embedding_backend": embedding_backend_name(),
            "embedding_model": embedding_model_name(),
        }
        doc.status = "ready"
        doc.extra = {**(doc.extra or {}), "stage": "可检索"}
        await db.commit()
        await db.refresh(doc)
    except Exception as exc:  # noqa: BLE001
        doc.status = "failed"
        doc.error_message = str(exc)
        await db.commit()
        raise RagError(f"文档处理失败: {exc}") from exc
    return _doc_dict(doc)


async def upload_and_ingest(
    db: AsyncSession,
    knowledge_base_id: str,
    filename: str,
    data: bytes,
    owner_id: str = "",
    *,
    background: bool = False,
) -> dict[str, Any]:
    await _get_kb_owned(db, knowledge_base_id, owner_id, write=True)
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_RAG_SUFFIXES:
        raise RagError("不支持的文件类型，请上传 PDF / DOCX / XLSX / TXT / MD / CSV")
    max_bytes = max(1, settings.rag_max_upload_mb) * 1024 * 1024
    if len(data) > max_bytes:
        raise RagError(f"文件超过 {settings.rag_max_upload_mb}MB 上限")
    content_hash = hashlib.sha256(data).hexdigest()
    duplicate = (
        await db.execute(
            select(Document.id, Document.filename).where(
                Document.knowledge_base_id == knowledge_base_id,
                Document.content_hash == content_hash,
            )
        )
    ).first()
    if duplicate:
        raise RagError(f"相同内容已存在：{duplicate.filename}")
    latest_version = int(
        (
            await db.execute(
                select(func.max(Document.version)).where(
                    Document.knowledge_base_id == knowledge_base_id,
                    Document.filename == filename,
                )
            )
        ).scalar_one_or_none()
        or 0
    )
    meta = save_file(data, filename, prefix="rag")
    doc = Document(
        knowledge_base_id=knowledge_base_id,
        filename=filename,
        file_id=meta["file_id"],
        object_name=meta["object_name"],
        mime_type=_guess_mime(filename),
        content_hash=content_hash,
        version=latest_version + 1,
        status="queued" if background else "processing",
        owner_id=owner_id or "",
        extra={"stored": meta["stored"], "local_path": meta.get("local_path", "")},
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    if background:
        asyncio.create_task(_background_ingest(doc.id))
        return _doc_dict(doc)

    return await ingest_document(db, doc.id)


async def _background_ingest(document_id: str) -> None:
    from app.db.session import SessionLocal

    async with SessionLocal() as db:
        try:
            await ingest_document(db, document_id)
        except Exception as exc:  # noqa: BLE001
            logger.exception("后台入库失败 doc=%s: %s", document_id, exc)


async def resume_pending_ingestions(limit: int = 20) -> int:
    """恢复服务重启前未完成的入库任务。

    文档状态保存在数据库，因此开发/单实例部署重启后可继续处理；
    多 worker 生产部署仍建议替换为专用任务队列。
    """
    from app.db.session import SessionLocal

    async with SessionLocal() as db:
        rows = await db.execute(
            select(Document.id)
            .where(Document.status.in_(["queued", "processing"]))
            .order_by(Document.created_at.asc())
            .limit(max(1, limit))
        )
        document_ids = list(rows.scalars().all())
        if document_ids:
            docs = (await db.execute(select(Document).where(Document.id.in_(document_ids)))).scalars().all()
            for doc in docs:
                doc.status = "queued"
            await db.commit()
    for document_id in document_ids:
        asyncio.create_task(_background_ingest(document_id))
    return len(document_ids)


async def queue_owner_reindex(db: AsyncSession, owner_id: str, limit: int | None = None) -> int:
    """将当前用户使用旧向量模型的文档加入重建队列。"""
    owned_kbs = select(KnowledgeBase.id).where(KnowledgeBase.owner_id == owner_id)
    docs = list(
        (
            await db.execute(
                select(Document)
                .where(Document.knowledge_base_id.in_(owned_kbs), Document.status == "ready")
                .order_by(Document.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    current_model = embedding_model_name()
    stale = [doc for doc in docs if (doc.extra or {}).get("embedding_model") != current_model]
    if limit is not None:
        stale = stale[: max(1, limit)]
    for doc in stale:
        doc.status = "queued"
    if stale:
        await db.commit()
    for doc in stale:
        asyncio.create_task(_background_ingest(doc.id))
    return len(stale)


async def reindex_document(db: AsyncSession, document_id: str, owner_id: str = "") -> dict[str, Any]:
    await _get_doc_owned(db, document_id, owner_id, write=True)
    return await ingest_document(db, document_id)


async def retry_document(db: AsyncSession, document_id: str, owner_id: str = "") -> dict[str, Any]:
    doc = await _get_doc_owned(db, document_id, owner_id, write=True)
    if doc.status != "failed":
        raise RagError("仅失败文档可重试")
    return await ingest_document(db, document_id)


async def list_documents(db: AsyncSession, knowledge_base_id: str, owner_id: str = "") -> list[dict[str, Any]]:
    await _get_kb_owned(db, knowledge_base_id, owner_id)
    result = await db.execute(
        select(Document).where(Document.knowledge_base_id == knowledge_base_id).order_by(Document.created_at.desc())
    )
    return [_doc_dict(d) for d in result.scalars().all()]


async def delete_document(db: AsyncSession, document_id: str, owner_id: str = "") -> None:
    doc = await _get_doc_owned(db, document_id, owner_id, write=True)
    file_id, object_name = doc.file_id, doc.object_name
    await db.delete(doc)
    await db.commit()
    delete_file(file_id, object_name)


def _doc_dict(doc: Document) -> dict[str, Any]:
    return {
        "id": doc.id,
        "knowledge_base_id": doc.knowledge_base_id,
        "filename": doc.filename,
        "file_id": doc.file_id,
        "status": doc.status,
        "chunk_count": doc.chunk_count,
        "error_message": doc.error_message or None,
        "stage": (doc.extra or {}).get("stage", doc.status),
        "mime_type": doc.mime_type,
        "content_hash": doc.content_hash,
        "version": doc.version,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
    }


def _guess_mime(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    return {
        ".pdf": "application/pdf",
        ".txt": "text/plain",
        ".md": "text/markdown",
        ".markdown": "text/markdown",
        ".csv": "text/csv",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    }.get(suffix, "application/octet-stream")


async def get_document_detail(db: AsyncSession, document_id: str, preview_chunks: int = 50, owner_id: str = "", focus_chunk: str | None = None) -> dict[str, Any]:
    doc = await _get_doc_owned(db, document_id, owner_id)
    chunks = list(
        (await db.execute(select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.chunk_index.asc())))
        .scalars()
        .all()
    )
    return {
        **_doc_dict(doc),
        "chunks": [
            {
                "id": c.id,
                "chunk_index": c.chunk_index,
                "content": c.content,
                "token_count": c.token_count,
                "preview": c.content[:160],
                "page": (c.extra or {}).get("page"),
                "sheet": (c.extra or {}).get("sheet"),
            }
            for c in sorted(chunks, key=lambda c: c.id != focus_chunk)[:preview_chunks]
        ],
        "chunk_total": len(chunks),
    }


async def list_query_logs(
    db: AsyncSession,
    knowledge_base_id: str | None = None,
    limit: int = 30,
    owner_id: str = "",
) -> list[dict[str, Any]]:
    stmt = select(RagQueryLog).order_by(RagQueryLog.created_at.desc()).limit(max(1, min(limit, 100)))
    if knowledge_base_id:
        stmt = stmt.where(RagQueryLog.knowledge_base_id == knowledge_base_id)
    if owner_id:
        stmt = stmt.where(RagQueryLog.owner_id == owner_id)
    rows = list((await db.execute(stmt)).scalars().all())
    return [
        {
            "id": r.id,
            "knowledge_base_id": r.knowledge_base_id,
            "question": r.question,
            "answer": (r.answer or "")[:400],
            "citations": r.citations or [],
            "hit": r.hit,
            "mode": r.mode,
            "latency_ms": r.latency_ms,
            "rating": r.rating,
            "feedback": r.feedback or "",
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


async def submit_query_feedback(
    db: AsyncSession,
    query_log_id: str,
    rating: int,
    feedback: str = "",
    owner_id: str = "",
) -> dict[str, Any]:
    log_row = await db.get(RagQueryLog, query_log_id)
    if not log_row or (owner_id and log_row.owner_id != owner_id):
        raise RagError("问答记录不存在")
    if rating not in {-1, 1}:
        raise RagError("评价只能是赞或踩")
    log_row.rating = rating
    log_row.feedback = redact_sensitive_text(feedback.strip()[:500])
    await db.commit()
    return {"id": log_row.id, "rating": log_row.rating, "feedback": log_row.feedback}


# ---------- 检索 ----------

async def _prefilter_chunk_ids(
    db: AsyncSession,
    question: str,
    kb_ids: list[str] | None,
    document_ids: list[str] | None,
    owner_id: str,
    limit: int = 300,
) -> list[str] | None:
    if "postgresql" not in (settings.database_url or ""):
        return None
    q_vec = await embed_query(question)
    vec_str = "[" + ",".join(f"{float(v):.8f}" for v in q_vec) + "]"
    clauses = ["c.embedding IS NOT NULL"]
    params: dict[str, Any] = {"qvec": vec_str, "lim": limit}
    if kb_ids:
        clauses.append("c.knowledge_base_id = ANY(:kb_ids)")
        params["kb_ids"] = kb_ids
    if document_ids:
        clauses.append("c.document_id = ANY(:doc_ids)")
        params["doc_ids"] = document_ids
    if owner_id:
        clauses.append("kb.owner_id = :oid")
        params["oid"] = owner_id
    where_sql = " AND ".join(clauses)
    sql = text(
        f"""
        SELECT c.id FROM chunks c
        JOIN knowledge_bases kb ON kb.id = c.knowledge_base_id
        WHERE {where_sql}
        ORDER BY c.embedding <=> CAST(:qvec AS vector)
        LIMIT :lim
        """
    )
    try:
        rows = (await db.execute(sql, params)).scalars().all()
        return list(rows)
    except Exception as exc:  # noqa: BLE001
        logger.debug("pgvector 预筛失败，回退全量: %s", exc)
        return None


def _rerank(question: str, scored: list[dict[str, Any]]) -> list[dict[str, Any]]:
    q_tokens = set(_tokenize(question))
    q_lower = question.lower()
    for row in scored:
        content = row["chunk"].content
        c_tokens = set(_tokenize(content))
        overlap = q_tokens & c_tokens
        query_coverage = len(overlap) / max(1, len(q_tokens))
        token_density = len(overlap) / max(1, min(len(c_tokens), len(q_tokens) * 4))
        phrase_bonus = 0.12 if q_lower in content.lower() else 0.0
        graph_bonus = entity_overlap_score(question, (row["chunk"].extra or {}).get("entities")) * 0.12
        row["graph_score"] = round(graph_bonus, 4)
        row["lexical_coverage"] = round(query_coverage, 4)
        row["rerank_score"] = (
            row["score"] * 0.62
            + query_coverage * 0.18
            + token_density * 0.08
            + phrase_bonus
            + graph_bonus
        )
    scored.sort(key=lambda x: x.get("rerank_score", x["score"]), reverse=True)
    return scored


async def retrieve(
    db: AsyncSession,
    question: str,
    *,
    knowledge_base_id: str | None = None,
    knowledge_base_ids: list[str] | None = None,
    document_ids: list[str] | None = None,
    top_k: int = 5,
    search_mode: str = "hybrid",
    min_score: float | None = None,
    owner_id: str = "",
) -> dict[str, Any]:
    question = (question or "").strip()
    if not question:
        raise RagError("问题不能为空")

    kb_ids = _resolve_kb_ids(knowledge_base_id, knowledge_base_ids)
    # Apply access and current-version filters before scoring, including shared libraries.
    pre_ids = None

    newer = aliased(Document)
    latest_ready = ~select(newer.id).where(
        newer.knowledge_base_id == Document.knowledge_base_id,
        newer.filename == Document.filename,
        newer.status == "ready",
        newer.version > Document.version,
    ).exists()
    stmt = select(Chunk).join(Document, Document.id == Chunk.document_id).where(Document.status == "ready")
    if not document_ids:
        stmt = stmt.where(latest_ready)
    if pre_ids:
        stmt = stmt.where(Chunk.id.in_(pre_ids))
    elif kb_ids:
        stmt = stmt.where(Chunk.knowledge_base_id.in_(kb_ids))
    if document_ids:
        stmt = stmt.where(Chunk.document_id.in_(document_ids))
    if owner_id and not pre_ids:
        owned = select(KnowledgeBase.id).where(_owner_kb_filter(owner_id))
        if kb_ids:
            owned = owned.where(KnowledgeBase.id.in_(kb_ids))
        stmt = stmt.where(Chunk.knowledge_base_id.in_(owned))

    chunks = list((await db.execute(stmt)).scalars().all())
    if not chunks:
        return {
            "items": [],
            "mode": search_mode,
            "total_chunks": 0,
            "question": question,
            "candidate_count": 0,
            "hit_threshold": min_score,
            "confidence": "none",
        }

    corpus_tokens = [_tokenize(c.content) for c in chunks]
    bm25 = BM25Okapi(corpus_tokens)
    bm25_scores = [float(x) for x in bm25.get_scores(_tokenize(question))]
    bm25_max = max(bm25_scores) or 1.0
    q_vec = [] if search_mode == "bm25" else await embed_query(question)
    vector_scores = [_cosine(q_vec, list(c.embedding) if c.embedding is not None else []) for c in chunks]

    scored: list[dict[str, Any]] = []
    for i, c in enumerate(chunks):
        bm_raw = bm25_scores[i]
        bm_n = bm_raw / bm25_max
        vec = vector_scores[i]
        if search_mode == "bm25":
            final = bm_n
        elif search_mode == "vector":
            final = vec
        else:
            overlap = len(set(_tokenize(question)) & set(_tokenize(c.content)))
            cover = min(1.0, overlap / max(1, len(set(_tokenize(question)))))
            # 未配置真实 Embedding 时降低本地哈希向量权重，
            # 避免把词法重合误包装成语义相似度。
            vector_weight = 0.38 if embedding_semantic_enabled() else 0.18
            final = (0.82 - vector_weight) * bm_n + vector_weight * vec + 0.18 * cover
        scored.append({"idx": i, "chunk": c, "bm25_score": round(bm_raw, 4), "vector_score": round(vec, 4), "score": round(final, 4)})

    scored = _rerank(question, scored)
    default_thresholds = _default_retrieval_thresholds()
    threshold = float(min_score) if min_score is not None else default_thresholds.get(search_mode, 0.12)
    candidates = [row for row in scored if row.get("rerank_score", row["score"]) >= threshold]

    # 优先保留多来源结果，避免一个长文档的相邻片段挤满全部引用。
    top: list[dict[str, Any]] = []
    per_document: dict[str, int] = {}
    for row in candidates:
        document_id = row["chunk"].document_id
        if per_document.get(document_id, 0) >= 3:
            continue
        row_tokens = set(_tokenize(row["chunk"].content))
        too_similar = False
        for selected in top:
            selected_tokens = set(_tokenize(selected["chunk"].content))
            similarity = len(row_tokens & selected_tokens) / max(1, len(row_tokens | selected_tokens))
            if similarity >= 0.82:
                too_similar = True
                break
        if too_similar:
            continue
        top.append(row)
        per_document[document_id] = per_document.get(document_id, 0) + 1
        if len(top) >= max(1, min(top_k, 20)):
            break
    if len(top) < min(len(candidates), max(1, min(top_k, 20))):
        selected_ids = {row["chunk"].id for row in top}
        top.extend(
            row for row in candidates
            if row["chunk"].id not in selected_ids
        )
        top = top[: max(1, min(top_k, 20))]

    doc_ids = {row["chunk"].document_id for row in top}
    documents = {}
    if doc_ids:
        doc_rows = (await db.execute(select(Document).where(Document.id.in_(doc_ids)))).scalars().all()
        documents = {doc.id: doc for doc in doc_rows}

    items = []
    for rank, row in enumerate(top, start=1):
        c: Chunk = row["chunk"]
        doc = documents.get(c.document_id)
        extra = c.extra or {}
        items.append(
            {
                "rank": rank,
                "chunk_id": c.id,
                "document_id": c.document_id,
                "filename": doc.filename if doc else "",
                "chunk_index": c.chunk_index,
                "page": extra.get("page"),
                "sheet": extra.get("sheet"),
                "score": round(row.get("rerank_score", row["score"]), 4),
                "bm25_score": row["bm25_score"],
                "vector_score": row["vector_score"],
                "graph_score": row.get("graph_score"),
                "lexical_coverage": row.get("lexical_coverage"),
                "snippet": c.content[:320],
                "content": c.content,
                "token_count": c.token_count,
            }
        )
    return {
        "items": items,
        "mode": search_mode,
        "total_chunks": len(chunks),
        "question": question,
        "knowledge_base_id": knowledge_base_id,
        "knowledge_base_ids": kb_ids,
        "candidate_count": len(candidates),
        "hit_threshold": threshold,
        "confidence": (
            "high" if items and items[0]["score"] >= 0.65
            else "medium" if items and items[0]["score"] >= 0.35
            else "low" if items
            else "none"
        ),
        "embedding_backend": embedding_backend_name(),
        "rerank_strategy": "hybrid_coverage_mmr",
    }


async def query_rag(
    db: AsyncSession,
    question: str,
    knowledge_base_id: str | None = None,
    knowledge_base_ids: list[str] | None = None,
    top_k: int = 5,
    search_mode: str = "hybrid",
    min_score: float | None = None,
    document_ids: list[str] | None = None,
    with_answer: bool = True,
    owner_id: str = "",
    response_format: str = "default",
    log_query: bool = True,
) -> dict[str, Any]:
    t0 = time.time()
    question = (question or "").strip()
    if not question:
        raise RagError("问题不能为空")

    async def _finish(payload: dict[str, Any], *, hit: bool) -> dict[str, Any]:
        latency = int((time.time() - t0) * 1000)
        payload["latency_ms"] = latency
        if not log_query:
            return payload
        try:
            log_row = RagQueryLog(
                knowledge_base_id=knowledge_base_id or (knowledge_base_ids[0] if knowledge_base_ids else None),
                question=redact_sensitive_text(question),
                answer=redact_sensitive_text(str(payload.get("answer") or "")),
                citations=payload.get("citations") or [],
                hit=hit,
                mode=str(payload.get("mode") or ""),
                latency_ms=latency,
                owner_id=owner_id or "",
            )
            db.add(log_row)
            await db.commit()
            payload["query_log_id"] = log_row.id
        except Exception as exc:  # noqa: BLE001
            logger.warning("写入 rag_query_logs 失败: %s", exc)
            await db.rollback()
        return payload

    retrieved = await retrieve(
        db,
        question,
        knowledge_base_id=knowledge_base_id,
        knowledge_base_ids=knowledge_base_ids,
        document_ids=document_ids,
        top_k=top_k,
        search_mode=search_mode,
        min_score=min_score,
        owner_id=owner_id,
    )
    citations = [
        {
            "rank": it["rank"],
            "chunk_id": it["chunk_id"],
            "document_id": it["document_id"],
            "filename": it["filename"],
            "chunk_index": it["chunk_index"],
            "page": it.get("page"),
            "sheet": it.get("sheet"),
            "score": it["score"],
            "bm25_score": it.get("bm25_score"),
            "vector_score": it.get("vector_score"),
            "snippet": it["snippet"],
            "source": it["filename"],
            "location": f"第{it['page']}页" if it.get("page") else (f"工作表:{it['sheet']}" if it.get("sheet") else f"片段#{it['chunk_index']}"),
            "citation_label": f"[{it['rank']}] {it['filename']}",
        }
        for it in retrieved["items"]
    ]

    if not citations:
        return await _finish(
            {
                "answer": "未检索到与问题相关的内容，请换个问法或检查文档是否已入库。",
                "citations": [],
                "knowledge_base_id": knowledge_base_id,
                "knowledge_base_ids": knowledge_base_ids,
                "mode": "no_hit",
                "search_mode": search_mode,
                "retrieval": retrieved,
                "suggestions": ["换个关键词试试", "先确认知识库里是否有相关文档", "尝试缩小到单个知识库提问"],
            },
            hit=False,
        )

    if not with_answer:
        return await _finish(
            {
                "answer": "",
                "citations": citations,
                "knowledge_base_id": knowledge_base_id,
                "mode": f"retrieve_{search_mode}",
                "search_mode": search_mode,
                "retrieval": retrieved,
                "task_id": f"task_{uuid4().hex[:10]}",
            },
            hit=True,
        )

    context = "\n\n".join(f"[{c['rank']}] {it['content']}" for c, it in zip(citations, retrieved["items"], strict=False))
    if response_format == "oa_policy":
        answer, structured = await _generate_oa_policy_answer(question, context, citations)
        return await _finish(
            {
                "answer": answer,
                "citations": citations,
                "structured": structured,
                "knowledge_base_id": knowledge_base_id,
                "mode": "oa_policy",
                "search_mode": search_mode,
                "suggestions": _suggest_followups(question, citations),
                "confidence": retrieved.get("confidence"),
                "llm_enabled": bool(settings.llm_api_key and settings.llm_model),
                "task_id": f"task_{uuid4().hex[:10]}",
            },
            hit=True,
        )

    answer = await _generate_answer(question, context, citations)
    return await _finish(
        {
            "answer": answer,
            "citations": citations,
            "knowledge_base_id": knowledge_base_id,
            "knowledge_base_ids": knowledge_base_ids,
            "mode": f"qa_{search_mode}",
            "search_mode": search_mode,
            "retrieval": {"total_chunks": retrieved["total_chunks"], "mode": retrieved["mode"]},
            "confidence": retrieved.get("confidence"),
            "suggestions": _suggest_followups(question, citations),
            "llm_enabled": bool(settings.llm_api_key and settings.llm_model),
            "task_id": f"task_{uuid4().hex[:10]}",
        },
        hit=True,
    )


async def query_rag_stream(
    db: AsyncSession,
    question: str,
    **kwargs: Any,
) -> AsyncIterator[str]:
    """先完成检索，再直接转发模型增量 token；客户端断开会取消上游流。"""
    started = time.time()
    response_format = str(kwargs.get("response_format") or "default")
    if response_format != "default":
        # OA 结构化 JSON 仍走完整生成，避免截断 JSON；普通问答使用真流式。
        data = await query_rag(db, question, **kwargs)
        yield f"data: {json.dumps({'type': 'meta', 'citations': data.get('citations', []), 'mode': data.get('mode'), 'confidence': data.get('confidence')}, ensure_ascii=False)}\n\n"
        answer = data.get("answer") or ""
        yield f"data: {json.dumps({'type': 'token', 'text': answer}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done', 'latency_ms': data.get('latency_ms'), 'task_id': data.get('task_id'), 'query_log_id': data.get('query_log_id'), 'suggestions': data.get('suggestions', []), 'llm_enabled': data.get('llm_enabled'), 'structured': data.get('structured')}, ensure_ascii=False)}\n\n"
        return

    base_kwargs = dict(kwargs)
    base_kwargs["with_answer"] = False
    base_kwargs["log_query"] = False
    base = await query_rag(db, question, **base_kwargs)
    citations = base.get("citations") or []
    confidence = (base.get("retrieval") or {}).get("confidence") or base.get("confidence")
    yield f"data: {json.dumps({'type': 'meta', 'citations': citations, 'mode': base.get('mode'), 'confidence': confidence}, ensure_ascii=False)}\n\n"

    answer_parts: list[str] = []
    llm_enabled = bool(settings.llm_api_key and settings.llm_model and citations)
    if not citations:
        fallback = base.get("answer") or "未检索到与问题相关的内容，请换个问法或检查文档是否已入库。"
        answer_parts.append(fallback)
        yield f"data: {json.dumps({'type': 'token', 'text': fallback}, ensure_ascii=False)}\n\n"
    elif llm_enabled:
        from openai import AsyncOpenAI

        retrieved_items = (base.get("retrieval") or {}).get("items") or []
        context = "\n\n".join(
            f"[{item.get('rank')}] {item.get('content') or item.get('snippet') or ''}"
            for item in retrieved_items
        )
        prompt = (
            "你是企业知识库助手。请仅根据给定资料回答问题，并在句末标注引用编号如 [1][2]。"
            "若资料不足请明确说明。\n\n"
            f"资料：\n{context}\n\n问题：{question}"
        )
        client = AsyncOpenAI(
            api_key=(settings.llm_api_key or "").strip(),
            base_url=(settings.llm_base_url or "").strip() or None,
        )
        try:
            stream = await client.chat.completions.create(
                model=(settings.llm_model or "").strip(),
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
                stream=True,
            )
            async for event in stream:
                token = event.choices[0].delta.content or ""
                if token:
                    answer_parts.append(token)
                    yield f"data: {json.dumps({'type': 'token', 'text': token}, ensure_ascii=False)}\n\n"
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM 流式回答失败: %s", exc)
            fallback = await _generate_answer(question, context, citations)
            answer_parts[:] = [fallback]
            yield f"data: {json.dumps({'type': 'token', 'text': fallback}, ensure_ascii=False)}\n\n"
    else:
        fallback = await _generate_answer(question, "", citations)
        answer_parts.append(fallback)
        yield f"data: {json.dumps({'type': 'token', 'text': fallback}, ensure_ascii=False)}\n\n"

    latency = int((time.time() - started) * 1000)
    log_row = RagQueryLog(
        knowledge_base_id=kwargs.get("knowledge_base_id") or ((kwargs.get("knowledge_base_ids") or [None])[0]),
        question=redact_sensitive_text(question),
        answer=redact_sensitive_text("".join(answer_parts)),
        citations=citations,
        hit=bool(citations),
        mode=f"qa_{kwargs.get('search_mode', 'hybrid')}" if citations else "no_hit",
        latency_ms=latency,
        owner_id=str(kwargs.get("owner_id") or ""),
    )
    db.add(log_row)
    await db.commit()
    done = {
        "type": "done",
        "latency_ms": latency,
        "task_id": f"task_{uuid4().hex[:10]}",
        "query_log_id": log_row.id,
        "suggestions": _suggest_followups(question, citations) if citations else [],
        "llm_enabled": llm_enabled,
    }
    yield f"data: {json.dumps(done, ensure_ascii=False)}\n\n"


def should_use_browser(question: str) -> bool:
    q = question.lower()
    return any(h in q for h in _WEB_HINTS)


def _suggest_followups(question: str, citations: list[dict[str, Any]]) -> list[str]:
    names = sorted({c.get("filename") or "" for c in citations if c.get("filename")})
    tips = [f"请结合引用更详细说明：{question}", "相关审批流程是怎样的？", "有没有例外或特殊情况？"]
    if names:
        tips.insert(1, f"《{names[0]}》里还有哪些相关条款？")
    return tips[:4]


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return max(0.0, dot / (na * nb))


async def _generate_answer(question: str, context: str, citations: list[dict[str, Any]]) -> str:
    api_key = (settings.llm_api_key or "").strip()
    model = (settings.llm_model or "").strip()
    if api_key and model:
        try:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(api_key=api_key, base_url=(settings.llm_base_url or "").strip() or None)
            prompt = (
                "你是企业知识库助手。请仅根据给定资料回答问题，并在句末标注引用编号如 [1][2]。"
                "若资料不足请明确说明。\n\n"
                f"资料：\n{context}\n\n问题：{question}"
            )
            resp = await client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
            )
            text = (resp.choices[0].message.content or "").strip()
            if text:
                return text
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM 回答失败: %s", exc)
    lines = [f"根据知识库检索，与「{question}」相关的内容如下："]
    for c in citations[:3]:
        loc = c.get("location") or c.get("filename")
        lines.append(f"\n[{c['rank']}] （来源：{loc}）\n{c['snippet']}")
    if not (api_key and model):
        lines.append("\n（未配置 LLM，当前为抽取式回答）")
    return "\n".join(lines)


async def _generate_oa_policy_answer(
    question: str, context: str, citations: list[dict[str, Any]]
) -> tuple[str, dict[str, Any]]:
    """OA 审批场景：结构化制度检索结果。"""
    default_structured = {
        "relevant_clauses": [c.get("snippet", "")[:200] for c in citations[:3]],
        "recommendation": "请结合制度条款与申请内容进行人工复核。",
        "confidence": round(float(citations[0].get("score") or 0.5), 2) if citations else 0.0,
        "citations": citations[:5],
    }
    api_key = (settings.llm_api_key or "").strip()
    model = (settings.llm_model or "").strip()
    if not (api_key and model):
        text = "；".join(default_structured["relevant_clauses"]) or "未找到明确制度条款。"
        return text, default_structured
    try:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=api_key, base_url=(settings.llm_base_url or "").strip() or None)
        prompt = (
            "你是企业 OA 审批助手。根据制度资料输出 JSON："
            '{"relevant_clauses":["..."], "recommendation":"同意/驳回/补充材料", "confidence":0.0-1.0, "summary":"一句话"}'
            f"\n\n资料：\n{context}\n\n申请/问题：{question}"
        )
        resp = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )
        raw = (resp.choices[0].message.content or "").strip()
        structured = default_structured
        try:
            m = re.search(r"\{.*\}", raw, re.S)
            if m:
                structured = {**default_structured, **json.loads(m.group())}
        except json.JSONDecodeError:
            structured = {**default_structured, "summary": raw}
        summary = structured.get("summary") or structured.get("recommendation") or raw
        return str(summary), structured
    except Exception as exc:  # noqa: BLE001
        logger.warning("OA policy LLM 失败: %s", exc)
        text = "；".join(default_structured["relevant_clauses"])
        return text, default_structured
