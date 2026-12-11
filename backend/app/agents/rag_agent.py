"""RAG Agent（周生栋）：统一 TaskResult，供工作流 / 多 Agent 调用。"""
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.common import TaskResult
from app.services import rag_service


def _result(task_id: str, *, status: str, output: dict[str, Any], next_action: str | None = None) -> TaskResult:
    return TaskResult(
        task_id=task_id,
        agent="rag_agent",
        status=status,
        output=output,
        artifacts=output.get("citations") or [],
        next_action=next_action,
    )


async def run_rag_task(
    db: AsyncSession,
    task_id: str | None,
    action: str,
    params: dict[str, Any],
) -> TaskResult:
    task_id = task_id or f"task_{uuid4().hex[:10]}"
    owner_id = str(params.get("owner_id") or "")
    try:
        if action in {"auto", "route"}:
            question = str(params.get("question") or params.get("query") or "")
            if rag_service.should_use_browser(question):
                from app.agents.browser_agent import run_browser_task

                br = await run_browser_task(
                    task_id,
                    action="research",
                    params={
                        "query": question,
                        "max_results": int(params.get("max_results", 6)),
                        "fetch_top": int(params.get("fetch_top", 3)),
                    },
                )
                if br.status == "success":
                    return _result(
                        task_id,
                        status="success",
                        output={
                            **br.output,
                            "route": "browser",
                            "answer": br.output.get("brief") or br.output.get("summary"),
                        },
                        next_action="browser_research",
                    )
            action = "query"

        if action in {"query", "ask", "oa_policy"}:
            fmt = "oa_policy" if action == "oa_policy" else str(params.get("response_format") or "default")
            data = await rag_service.query_rag(
                db,
                question=str(params.get("question") or params.get("query") or ""),
                knowledge_base_id=params.get("knowledge_base_id"),
                knowledge_base_ids=params.get("knowledge_base_ids"),
                document_ids=params.get("document_ids"),
                top_k=int(params.get("top_k", 5)),
                search_mode=str(params.get("search_mode") or "hybrid"),
                min_score=float(params["min_score"]) if params.get("min_score") is not None else None,
                with_answer=True,
                owner_id=owner_id,
                response_format=fmt,
            )
            return _result(task_id, status="success", output=data, next_action="cite")

        if action in {"search", "retrieve"}:
            data = await rag_service.retrieve(
                db,
                str(params.get("question") or params.get("query") or ""),
                knowledge_base_id=params.get("knowledge_base_id"),
                knowledge_base_ids=params.get("knowledge_base_ids"),
                document_ids=params.get("document_ids"),
                top_k=int(params.get("top_k", 8)),
                search_mode=str(params.get("search_mode") or "hybrid"),
                min_score=float(params["min_score"]) if params.get("min_score") is not None else None,
                owner_id=owner_id,
            )
            return _result(task_id, status="success", output=data)

        if action == "list_kb":
            data = await rag_service.list_knowledge_bases(db, owner_id)
            return _result(task_id, status="success", output={"items": data})

        if action == "list_docs":
            kb_id = params.get("knowledge_base_id")
            if not kb_id:
                return _result(task_id, status="failed", output={"error": "缺少 knowledge_base_id"})
            data = await rag_service.list_documents(db, kb_id, owner_id)
            return _result(task_id, status="success", output={"items": data})

        if action == "document_detail":
            doc_id = params.get("document_id")
            if not doc_id:
                return _result(task_id, status="failed", output={"error": "缺少 document_id"})
            data = await rag_service.get_document_detail(db, doc_id, owner_id=owner_id)
            return _result(task_id, status="success", output=data)

        if action == "reindex":
            doc_id = params.get("document_id")
            if not doc_id:
                return _result(task_id, status="failed", output={"error": "缺少 document_id"})
            data = await rag_service.reindex_document(db, doc_id, owner_id)
            return _result(task_id, status="success", output=data)

        return _result(task_id, status="failed", output={"error": f"未知 action: {action}"})
    except rag_service.RagError as exc:
        return _result(task_id, status="failed", output={"error": str(exc)})
    except Exception as exc:  # noqa: BLE001
        return _result(task_id, status="failed", output={"error": str(exc)})
