"""多 Agent 三源裁决：对外草稿 / 内部风险 / 分源驳回与再合成。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import email_client
from app.agents.orchestrator.graph import _synthesize_inquiry_response
from app.models.workflow import AgentRun
from app.services.agent_run_service import get_agent_run_detail, list_agent_runs


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _output_of(run: AgentRun) -> dict[str, Any]:
    result = run.result if isinstance(run.result, dict) else {}
    output = result.get("output") if isinstance(result.get("output"), dict) else {}
    return output


def _inquiry_of(output: dict[str, Any]) -> dict[str, Any]:
    inquiry = output.get("inquiry_synthesis")
    return inquiry if isinstance(inquiry, dict) else {}


def _source_cards(output: dict[str, Any], *, task: str, file_id: str | None) -> list[dict[str, Any]]:
    email_r = output.get("email_result") if isinstance(output.get("email_result"), dict) else {}
    # stored under result root sometimes
    return_sources: list[dict[str, Any]] = []

    # Prefer nested in full result
    return_sources.append(
        {
            "id": "email",
            "label": "邮件 Agent",
            "status": str(email_r.get("status") or ("success" if email_r else "missing")),
            "summary": str(
                (email_r.get("subject") if email_r else None)
                or (email_r.get("draft") or "")[:80]
                or "无邮件结果"
            ),
            "view_path": "/email?from=multi-agent&folder=inbox",
            "rejectable": True,
        }
    )

    rag_r = output.get("rag_result") if isinstance(output.get("rag_result"), dict) else {}
    hit = rag_r.get("hit_count")
    return_sources.append(
        {
            "id": "rag",
            "label": "RAG 知识库",
            "status": str(rag_r.get("status") or ("success" if rag_r else "missing")),
            "summary": f"命中 {hit} 条" if hit is not None else str(rag_r.get("reason") or "无检索结果")[:80],
            "view_path": f"/rag?from=multi-agent&tab=search&q={quote((task or '报价')[:40])}",
            "rejectable": True,
        }
    )

    excel_r = output.get("excel_result") if isinstance(output.get("excel_result"), dict) else {}
    # also try result payload top-level from graph return
    return_sources.append(
        {
            "id": "excel",
            "label": "Excel 销售表",
            "status": str(excel_r.get("status") or ("success" if excel_r else "missing")),
            "summary": (
                f"file_id={file_id or excel_r.get('file_id') or '-'}"
                if excel_r
                else "无表格结果"
            ),
            "view_path": f"/excel?from=multi-agent&file_id={quote(str(file_id or excel_r.get('file_id') or ''))}",
            "rejectable": True,
        }
    )
    return return_sources


def enrich_output_from_result(run: AgentRun) -> dict[str, Any]:
    """把 graph 返回里的 email/rag/excel_result 提升到 output，便于裁决。"""
    result = dict(run.result or {})
    output = dict(result.get("output") or {}) if isinstance(result.get("output"), dict) else {}
    for key in ("email_result", "rag_result", "excel_result", "inquiry_synthesis"):
        if key not in output and isinstance(result.get(key), dict):
            output[key] = result[key]
        # also nested under output already from some saves
    # graph stores them at top-level of invoke return, save_agent_run stores full result
    top = result
    if isinstance(top.get("output"), dict):
        # check sibling keys on result (run_multi_agent_task return shape)
        pass
    for key in ("email_result", "rag_result", "excel_result"):
        if key not in output and isinstance(top.get(key), dict):
            output[key] = top[key]
    # Some saves put them only inside output from run_multi_agent_task — check nested result.output
    nested = top.get("output") if isinstance(top.get("output"), dict) else {}
    for key in ("email_result", "rag_result", "excel_result", "inquiry_synthesis", "draft_email_id"):
        if key not in output and key in nested:
            output[key] = nested[key]
    return output


def build_adjudicate_snapshot(run: AgentRun) -> dict[str, Any]:
    output = enrich_output_from_result(run)
    inquiry = _inquiry_of(output)
    adjudication = output.get("adjudication") if isinstance(output.get("adjudication"), dict) else {}
    rejected = list(adjudication.get("rejected_sources") or [])

    # Prefer results from full graph return stored in run.result
    result = run.result if isinstance(run.result, dict) else {}
    email_r = output.get("email_result") or result.get("email_result") or {}
    rag_r = output.get("rag_result") or result.get("rag_result") or {}
    excel_r = output.get("excel_result") or result.get("excel_result") or {}
    if isinstance(email_r, dict):
        output["email_result"] = email_r
    if isinstance(rag_r, dict):
        output["rag_result"] = rag_r
    if isinstance(excel_r, dict):
        output["excel_result"] = excel_r

    file_id = None
    if isinstance(excel_r, dict):
        file_id = excel_r.get("file_id")
    input_meta = {}
    if isinstance(result.get("output"), dict):
        input_meta = result["output"]

    sources = _source_cards(output, task=run.task, file_id=str(file_id) if file_id else None)
    for s in sources:
        s["rejected"] = s["id"] in rejected

    external = str(
        adjudication.get("external_draft")
        or inquiry.get("external_draft")
        or output.get("summary")
        or ""
    )
    risks = adjudication.get("internal_risks") or inquiry.get("internal_risks") or []
    if not isinstance(risks, list):
        risks = []

    draft_email_id = output.get("draft_email_id") or input_meta.get("draft_email_id")

    return {
        "run_id": run.id,
        "task_id": run.task_id,
        "task": run.task,
        "status": run.status,
        "planner_source": run.planner_source,
        "has_inquiry": bool(inquiry) or bool(adjudication),
        "external_draft": external,
        "internal_risks": [str(r) for r in risks[:5]],
        "sources": sources,
        "rejected_sources": rejected,
        "draft_email_id": draft_email_id,
        "adjudication": {
            "adopted_risk_indexes": list(adjudication.get("adopted_risk_indexes") or []),
            "updated_at": adjudication.get("updated_at"),
            "events": list(adjudication.get("events") or [])[-12:],
        },
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


async def list_adjudicate_runs(
    db: AsyncSession, *, owner_id: str, limit: int = 20
) -> list[dict[str, Any]]:
    data = await list_agent_runs(db, owner_id=owner_id, page=1, page_size=min(limit, 50))
    items = []
    for row in data.get("items") or []:
        # list_agent_runs returns dicts — need full runs for inquiry check
        task_id = row.get("task_id")
        if not task_id:
            continue
        run = await get_agent_run_detail(db, task_id=str(task_id), owner_id=owner_id)
        if run is None:
            continue
        snap = build_adjudicate_snapshot(run)
        items.append(
            {
                "task_id": run.task_id,
                "run_id": run.id,
                "task": (run.task or "")[:80],
                "status": run.status,
                "has_inquiry": snap["has_inquiry"],
                "risk_count": len(snap["internal_risks"]),
                "draft_email_id": snap["draft_email_id"],
                "created_at": snap["created_at"],
            }
        )
    # Prefer inquiry runs, then newest
    items.sort(key=lambda x: (0 if x["has_inquiry"] else 1, x.get("created_at") or ""), reverse=False)
    # newest first within groups: re-sort by created_at desc with inquiry boost
    items.sort(key=lambda x: (x["has_inquiry"], x.get("created_at") or ""), reverse=True)
    return items[:limit]


def _persist_output(run: AgentRun, output: dict[str, Any]) -> None:
    result = dict(run.result or {})
    result["output"] = output
    # keep top-level mirrors for compatibility
    for key in ("email_result", "rag_result", "excel_result", "inquiry_synthesis"):
        if key in output:
            result[key] = output[key]
    run.result = result


async def apply_adjudication(
    db: AsyncSession,
    *,
    task_id: str,
    owner_id: str,
    external_draft: str | None = None,
    adopt_risk_indexes: list[int] | None = None,
    reject_sources: list[str] | None = None,
    sync_draft_mail: bool = True,
) -> dict[str, Any]:
    run = await get_agent_run_detail(db, task_id=task_id, owner_id=owner_id)
    if run is None:
        raise KeyError("run not found")

    output = enrich_output_from_result(run)
    inquiry = dict(_inquiry_of(output))
    adjudication = dict(output.get("adjudication") or {})

    draft = external_draft if external_draft is not None else str(
        adjudication.get("external_draft") or inquiry.get("external_draft") or ""
    )
    risks = list(inquiry.get("internal_risks") or adjudication.get("internal_risks") or [])

    adopted = list(adopt_risk_indexes or adjudication.get("adopted_risk_indexes") or [])
    if adopt_risk_indexes is not None:
        # 采纳风险：把选中风险写进对外草稿尾注（人审可再删）
        notes = []
        for idx in adopt_risk_indexes:
            if 0 <= idx < len(risks):
                notes.append(f"- {risks[idx]}")
                if idx not in adopted:
                    adopted.append(idx)
        if notes:
            marker = "\n\n【裁决修订·已吸纳风险约束】\n" + "\n".join(notes)
            if "【裁决修订·已吸纳风险约束】" in draft:
                draft = draft.split("【裁决修订·已吸纳风险约束】", 1)[0].rstrip()
            draft = draft.rstrip() + marker

    rejected = list(adjudication.get("rejected_sources") or [])
    if reject_sources is not None:
        rejected = [s for s in reject_sources if s in {"email", "rag", "excel"}]

    events = list(adjudication.get("events") or [])
    events.append(
        {
            "at": _utcnow().isoformat(),
            "type": "apply",
            "adopted": adopted,
            "rejected": rejected,
        }
    )

    adjudication.update(
        {
            "external_draft": draft,
            "internal_risks": risks,
            "adopted_risk_indexes": adopted,
            "rejected_sources": rejected,
            "updated_at": _utcnow().isoformat(),
            "events": events[-20:],
        }
    )
    output["adjudication"] = adjudication
    if inquiry:
        inquiry["external_draft"] = draft
        inquiry["internal_risks"] = risks
        output["inquiry_synthesis"] = inquiry

    draft_email_id = output.get("draft_email_id")
    if sync_draft_mail and draft_email_id is not None:
        try:
            body = draft
            if risks:
                body += "\n\n---\n【内部风险提示】（供内部参考，请勿直接对外发送）\n"
                body += "\n".join(f"{i + 1}. {r}" for i, r in enumerate(risks[:3]))
            email_client.update_email_body(
                email_id=int(draft_email_id),
                body=body,
                owner_id=owner_id,
            )
            events.append({"at": _utcnow().isoformat(), "type": "sync_draft_mail", "id": draft_email_id})
            adjudication["events"] = events[-20:]
            output["adjudication"] = adjudication
        except Exception as exc:  # noqa: BLE001
            events.append({"at": _utcnow().isoformat(), "type": "sync_draft_mail_failed", "error": str(exc)[:120]})
            adjudication["events"] = events[-20:]
            output["adjudication"] = adjudication

    _persist_output(run, output)
    await db.commit()
    await db.refresh(run)
    return build_adjudicate_snapshot(run)


async def resynthesize(
    db: AsyncSession,
    *,
    task_id: str,
    owner_id: str,
) -> dict[str, Any]:
    """按已驳回源置空后，再次调用 _synthesize_inquiry_response。"""
    run = await get_agent_run_detail(db, task_id=task_id, owner_id=owner_id)
    if run is None:
        raise KeyError("run not found")

    output = enrich_output_from_result(run)
    result = run.result if isinstance(run.result, dict) else {}
    email_out = dict(output.get("email_result") or result.get("email_result") or {})
    rag_out = dict(output.get("rag_result") or result.get("rag_result") or {})
    excel_out = dict(output.get("excel_result") or result.get("excel_result") or {})
    adjudication = dict(output.get("adjudication") or {})
    rejected = set(adjudication.get("rejected_sources") or [])

    if "email" in rejected:
        email_out = {"status": "rejected", "mock": True}
    if "rag" in rejected:
        rag_out = {"status": "rejected", "hit_count": 0, "items": []}
    if "excel" in rejected:
        excel_out = {"status": "rejected", "mock": True}

    pack = _synthesize_inquiry_response(
        task=run.task or "",
        email_out=email_out,
        rag_out=rag_out,
        excel_out=excel_out,
    )
    output["inquiry_synthesis"] = pack
    adjudication["external_draft"] = pack.get("external_draft")
    adjudication["internal_risks"] = pack.get("internal_risks")
    events = list(adjudication.get("events") or [])
    events.append(
        {
            "at": _utcnow().isoformat(),
            "type": "resynth",
            "rejected": list(rejected),
        }
    )
    adjudication["events"] = events[-20:]
    adjudication["updated_at"] = _utcnow().isoformat()
    output["adjudication"] = adjudication
    _persist_output(run, output)
    await db.commit()
    await db.refresh(run)
    return build_adjudicate_snapshot(run)
