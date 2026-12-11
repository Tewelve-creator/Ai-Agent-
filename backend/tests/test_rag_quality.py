from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.base import Base
from app.models.rag import Chunk, Document, KnowledgeBase
from app.models.rag_log import RagQueryLog
from app.services import rag_service
from app.services.rag_service import (
    _tokenize,
    chunk_text,
    embed_texts,
    get_stats,
    redact_sensitive_text,
    retrieve,
    submit_query_feedback,
)


def test_chinese_tokenizer_keeps_terms_and_ngrams() -> None:
    tokens = _tokenize("企业知识库 RAG Hybrid Search")
    assert "知识" in tokens
    assert "知识库" in tokens
    assert "rag" in tokens
    assert "hybrid" in tokens


def test_semantic_chunking_respects_sentence_boundaries_and_limit() -> None:
    text = "第一章：差旅制度\n员工出差前需要提交申请。部门负责人完成审批。" * 18
    chunks = chunk_text(text, chunk_size=320, overlap=50)
    assert len(chunks) > 1
    assert all(0 < len(item) <= 320 for item in chunks)
    assert any("部门负责人完成审批。" in item for item in chunks)


def test_audit_log_redacts_common_sensitive_values() -> None:
    value = redact_sensitive_text("联系 13812345678，邮箱 alice@example.com，身份证 110101199001011234")
    assert "13812345678" not in value
    assert "alice@example.com" not in value
    assert "110101199001011234" not in value


@pytest.mark.asyncio
async def test_empty_stats_are_truthful() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        stats = await get_stats(db, "owner-a")
        assert stats["parse_progress"] == 0
        assert stats["hit_rate"] == 0
        assert stats["query_count"] == 0
    await engine.dispose()


@pytest.mark.asyncio
async def test_hybrid_retrieval_prioritizes_relevant_policy() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    owner = "owner-rag"
    async with factory() as db:
        kb = KnowledgeBase(id="kb-test", name="制度库", owner_id=owner)
        doc = Document(
            id="doc-test",
            knowledge_base_id=kb.id,
            filename="差旅报销制度.md",
            file_id="file-test",
            status="ready",
            chunk_count=2,
            owner_id=owner,
        )
        relevant = "差旅报销标准：差旅费必须在返程后五个工作日内提交，并由部门负责人审批。"
        unrelated = "企业微信通讯录支持员工信息管理和组织架构展示。"
        relevant_vec, unrelated_vec = await embed_texts([relevant, unrelated])
        db.add_all(
            [
                kb,
                doc,
                Chunk(id="chunk-relevant", document_id=doc.id, knowledge_base_id=kb.id, chunk_index=0, content=relevant, token_count=len(_tokenize(relevant)), embedding=relevant_vec, extra={}),
                Chunk(id="chunk-unrelated", document_id=doc.id, knowledge_base_id=kb.id, chunk_index=1, content=unrelated, token_count=len(_tokenize(unrelated)), embedding=unrelated_vec, extra={}),
            ]
        )
        await db.commit()
        # 此用例只验证排序；拒答阈值由多文档真实 API 评测覆盖。
        result = await retrieve(
            db,
            "差旅费报销审批标准是什么？",
            knowledge_base_id=kb.id,
            owner_id=owner,
            min_score=0,
        )
        assert result["items"]
        assert result["items"][0]["chunk_id"] == "chunk-relevant"
        assert result["rerank_strategy"] == "hybrid_coverage_mmr"
    await engine.dispose()


@pytest.mark.asyncio
async def test_semantic_embedding_failure_does_not_silently_write_hash_vectors(monkeypatch) -> None:
    monkeypatch.setattr(rag_service, "embedding_backend_name", lambda: "local_model")

    async def fail_embedding(*_args, **_kwargs):
        return None

    monkeypatch.setattr(rag_service, "_try_local_model_embed", fail_embedding)
    with pytest.raises(rag_service.RagError, match="已停止入库"):
        await rag_service.embed_texts(["测试文档"])


@pytest.mark.asyncio
async def test_rag_feedback_is_owner_scoped_and_persisted() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        row = RagQueryLog(id="log-feedback", question="测试", owner_id="owner-a")
        db.add(row)
        await db.commit()
        saved = await submit_query_feedback(db, row.id, 1, "联系我 13812345678", "owner-a")
        assert saved["rating"] == 1
        assert "13812345678" not in saved["feedback"]
        with pytest.raises(rag_service.RagError):
            await submit_query_feedback(db, row.id, -1, "", "owner-b")
    await engine.dispose()
