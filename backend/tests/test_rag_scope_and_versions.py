import pytest
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
import app.models
from app.db.base import Base
from app.models.rag import KnowledgeBase, KnowledgeGrant, Document, Chunk
from app.services import rag_service as svc
from app.api.v1.endpoints.rag import agent

@pytest.mark.asyncio
async def test_agent_ignores_supplied_identity(monkeypatch):
    async def capture(*args, **kwargs):
        return kwargs["params"]
    monkeypatch.setattr("app.api.v1.endpoints.rag.run_rag_task", capture)
    for forged in ["", "another-user"]:
        assert (await agent({"params": {"owner_id": forged}}, db=None, owner_id="actual"))["owner_id"] == "actual"

@pytest.mark.asyncio
async def test_shared_read_only_latest_version_and_revocation(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        db.add(KnowledgeBase(id="kb", name="policy", owner_id="owner"))
        db.add(KnowledgeGrant(knowledge_base_id="kb", member_id="reader", access="read"))
        for version in [1, 2]:
            db.add(Document(id=f"d{version}", knowledge_base_id="kb", filename="policy.txt", file_id=f"f{version}", version=version, status="ready"))
            db.add(Chunk(id=f"c{version}", document_id=f"d{version}", knowledge_base_id="kb", content=f"travel policy version {version}"))
        await db.commit()
        assert (await svc._get_kb_owned(db, "kb", "reader")).id == "kb"
        with pytest.raises(svc.RagError):
            await svc._get_kb_owned(db, "kb", "reader", write=True)
        with pytest.raises(svc.RagError):
            await svc._get_kb_owned(db, "kb", "outsider")
        async def no_embedding(*args):
            raise AssertionError("BM25 must not call embeddings")
        monkeypatch.setattr(svc, "embed_query", no_embedding)
        result = await svc.retrieve(db, "travel policy", owner_id="reader", search_mode="bm25", min_score=0)
        assert result["items"] and all(x["document_id"] == "d2" for x in result["items"])
        grant = await db.get(KnowledgeGrant, ("kb", "reader"))
        await db.delete(grant)
        await db.commit()
        assert not (await svc.retrieve(db, "travel", owner_id="reader", search_mode="bm25"))["items"]
    await engine.dispose()
