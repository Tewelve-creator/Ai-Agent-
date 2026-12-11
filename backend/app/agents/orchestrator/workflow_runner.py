import asyncio
import concurrent.futures
import json
import logging
import operator
import threading
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Callable, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.agents.orchestrator import email_client
from app.agents.orchestrator import rag_client
from app.services.llm_service import chat_json, llm_configured

logger = logging.getLogger("app.workflow.runner")

# 邮件工作流不能被单次模型调用长期阻塞；超时后继续使用 RAG 启发式草稿，交给人工审核。
WORKFLOW_LLM_TIMEOUT_SECONDS = 45.0

# 人工审核暂停态落盘，避免 uvicorn --reload / 进程重启后丢失
_PENDING_LOCK = threading.Lock()
_PENDING_FILE = Path(__file__).resolve().parents[3] / "storage" / "workflow_pending_runs.json"


def _merge_dict(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {**left, **right}


class WorkflowRunState(TypedDict):
    # 注意：此文件不要使用 from __future__ import annotations
    # 否则 LangGraph 无法识别 Annotated reducer，并行节点会报 INVALID_CONCURRENT_GRAPH_UPDATE
    logs: Annotated[list[dict[str, Any]], operator.add]
    context: Annotated[dict[str, Any], _merge_dict]
    branch: str
    status: str


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _log_item(
    message: str,
    *,
    level: str = "info",
    node_id: str | None = None,
    node_type: str | None = None,
    task_id: str | None = None,
    workflow_id: str | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "time": _now(),
        "level": level,
        "message": message,
    }
    if node_id:
        item["node_id"] = node_id
    if node_type:
        item["node_type"] = node_type
    if task_id:
        item["task_id"] = task_id
    if workflow_id:
        item["workflow_id"] = workflow_id

    log_fn = getattr(logger, level if level in ("debug", "info", "warning", "error") else "info")
    extra = {k: v for k, v in (("task_id", task_id), ("workflow_id", workflow_id), ("node_id", node_id)) if v}
    log_fn(message, extra=extra)
    return item


def _node_type(node: dict[str, Any]) -> str:
    data = node.get("data") or {}
    return str(data.get("nodeType") or node.get("type") or "unknown")


def _node_label(node: dict[str, Any]) -> str:
    data = node.get("data") or {}
    return str(data.get("label") or node.get("id") or "未命名节点")


def _node_config(node: dict[str, Any]) -> dict[str, Any]:
    data = node.get("data") or {}
    config = data.get("config") or {}
    return config if isinstance(config, dict) else {}


def _resolve_email_id(state: WorkflowRunState, config: dict[str, Any]) -> int | None:
    ctx = state.get("context") or {}
    for key in ("email_id", "emailId"):
        raw = ctx.get(key)
        if raw is None:
            raw = config.get(key)
        if raw is None:
            continue
        try:
            return int(raw)
        except (TypeError, ValueError):
            continue
    email = ctx.get("email")
    if isinstance(email, dict) and email.get("id") is not None:
        try:
            return int(email["id"])
        except (TypeError, ValueError):
            return None
    return None


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _format_rag_context(items: list[Any], *, limit: int = 5) -> str:
    lines: list[str] = []
    for i, item in enumerate(items[:limit], start=1):
        if not isinstance(item, dict):
            continue
        src = str(item.get("filename") or item.get("source") or f"片段{i}")
        snip = str(item.get("snippet") or item.get("content") or "").strip()
        if not snip:
            continue
        lines.append(f"[{i}] 来源《{src}》：{snip[:280]}")
    return "\n".join(lines)


def _heuristic_reply_with_rag(
    *,
    subject: str,
    sender: str,
    body: str,
    rag_items: list[Any],
    tone: str = "professional",
) -> str:
    """无 LLM 时：基于原信意图 + 知识库要点生成「答复型」草稿，避免复述原文。"""
    name = sender.split("<")[0].strip() or "您好"
    if "@" in name:
        name = name.split("@")[0]
    rag_lines = _format_rag_context(rag_items)
    body_hint = (body or "").replace("\n", " ").strip()[:80]

    lines = [
        f"{name}，您好：",
        "",
        f"关于贵司来信「{subject}」，我们已结合内部制度/知识库进行核对，回复如下。",
        "",
    ]
    if rag_lines:
        lines.append("【依据知识库的答复要点】")
        for block in rag_lines.split("\n"):
            # 把检索片段改写成答复语气，而不是粘贴原信
            lines.append(f"- {block}")
        lines.append("")
        lines.append(
            "综上：请相关责任人按制度完成确认与会签；若缺陷已关闭且满足上线准入标准，"
            "可按计划窗口推进上线，并请各模块负责人回复确认意见。"
        )
    else:
        lines.extend(
            [
                "当前知识库暂未检索到直接匹配条款，我们已记录来信诉求"
                + (f"（摘要：{body_hint}…）" if body_hint else "")
                + "，将由专人复核后补充正式答复。",
                "",
                "请先确认：期望上线时间、待关闭缺陷清单、以及会签角色名单，便于我们尽快跟进。",
            ]
        )
    if tone == "friendly":
        lines.extend(["", "如有不清楚的地方，随时告诉我。", "", "谢谢！"])
    else:
        lines.extend(["", "如有补充材料或需调整时间窗口，欢迎回复本邮件。", "", "此致", "敬礼"])
    return "\n".join(lines)


def _is_fast_demo(state: WorkflowRunState) -> bool:
    ctx = state.get("context") or {}
    return bool(ctx.get("fast_demo") or ctx.get("demo_fast"))


def _compose_workflow_reply(
    *,
    subject: str,
    sender: str,
    body: str,
    rag_items: list[Any],
    tone: str = "professional",
    force_heuristic: bool = False,
) -> tuple[str, str]:
    """返回 (draft, mode)。优先 LLM+RAG；否则启发式+RAG。"""
    rag_block = _format_rag_context(rag_items)
    if not force_heuristic and llm_configured():
        try:
            system = (
                "你是企业邮件回复助手。根据「来信」与「知识库检索结果」写一封完整中文商务回复。"
                "要求：1) 不要复述或粘贴来信原文；2) 明确回应来信诉求；"
                "3) 若有知识库内容，必须把制度/要点改写成可执行答复并标注依据编号如[1]；"
                "4) 含称呼与落款；5) 只输出 JSON：{\"reply\":\"...\"}。"
            )
            prompt = (
                f"语气: {tone}\n发件人: {sender}\n主题: {subject}\n\n"
                f"来信正文（仅供理解意图，禁止照抄）：\n{(body or '')[:2500]}\n\n"
                f"知识库检索结果：\n{rag_block or '（无命中）'}"
            )
            raw = _run_async(
                asyncio.wait_for(
                    chat_json(prompt, system=system),
                    timeout=WORKFLOW_LLM_TIMEOUT_SECONDS,
                )
            )
            text = (raw or "").strip()
            try:
                import re

                m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
                if m:
                    text = m.group(1).strip()
                data = json.loads(text)
            except Exception:
                import re

                m = re.search(r"\{[\s\S]*\}", text)
                data = json.loads(m.group(0)) if m else {}
            reply = data.get("reply") if isinstance(data, dict) else None
            if isinstance(reply, str) and reply.strip():
                return reply.strip(), "llm+rag" if rag_block else "llm"
        except Exception as exc:  # noqa: BLE001
            logger.warning("workflow AI generate LLM failed, fallback heuristic: %s", exc)

    return (
        _heuristic_reply_with_rag(
            subject=subject, sender=sender, body=body, rag_items=rag_items, tone=tone
        ),
        "heuristic+rag" if rag_block else "heuristic",
    )


def _resolve_rag_question(state: WorkflowRunState, config: dict[str, Any]) -> str:
    raw = config.get("query") or config.get("question")
    if raw:
        return str(raw).strip()
    ctx = state.get("context") or {}
    extract = ctx.get("extract") if isinstance(ctx.get("extract"), dict) else {}
    demands = extract.get("demands") if isinstance(extract, dict) else None
    if isinstance(demands, list) and demands:
        return str(demands[0]).strip()
    email = ctx.get("email") if isinstance(ctx.get("email"), dict) else {}
    subject = email.get("subject")
    if subject:
        return str(subject).strip()
    draft = ctx.get("draft")
    if isinstance(draft, str) and draft.strip():
        return draft.strip()[:200]
    return "办公制度与常见问题"


def _short(text: str, limit: int = 80) -> str:
    text = (text or "").replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _resolve_account_email(state: WorkflowRunState, config: dict[str, Any] | None = None) -> str:
    ctx = state.get("context") or {}
    cfg = config or {}
    for key in ("account_email", "mailbox", "account"):
        raw = ctx.get(key)
        if raw is None:
            raw = cfg.get(key)
        if isinstance(raw, str) and raw.strip() and "@" in raw:
            return raw.strip()
    email_meta = ctx.get("email") if isinstance(ctx.get("email"), dict) else {}
    for key in ("mailbox", "recipients"):
        raw = email_meta.get(key)
        if not isinstance(raw, str):
            continue
        for part in raw.replace(";", ",").split(","):
            addr = part.strip()
            if "<" in addr and ">" in addr:
                addr = addr.split("<", 1)[1].split(">", 1)[0].strip()
            if "@" in addr:
                return addr
    return "admin@aiagent.com"


def _resolve_owner_id(state: WorkflowRunState) -> str:
    owner_id = str((state.get("context") or {}).get("owner_id") or "").strip()
    if not owner_id:
        raise ValueError("工作流缺少 owner_id，拒绝跨模块访问")
    return owner_id


def _run_step(node: dict[str, Any], state: WorkflowRunState) -> dict[str, Any]:
    """执行单个节点：邮件相关走 /email API，其余暂 mock。"""
    nid = str(node["id"])
    ntype = _node_type(node)
    label = _node_label(node)
    config = _node_config(node)
    ctx: dict[str, Any] = {}
    branch = state.get("branch") or "通过"
    logs: list[dict[str, Any]]
    skip_on_fail = bool(config.get("skip_on_failure") or config.get("continue_on_error"))
    account_email = _resolve_account_email(state, config)

    if ntype == "trigger":
        logs = [_log_item(f"触发器「{label}」启动流程", node_id=nid, node_type=ntype)]
        ctx["triggered"] = True
        ctx["account_email"] = account_email
        email_id = _resolve_email_id(state, config)
        unread_only = bool(config.get("unread_only", True))
        if email_id is None and str(config.get("source") or "inbox") == "inbox":
            # 交办下发启动的流程：不要去捞收件箱，避免 extract 超时把「发出」拖成数分钟
            ctx_src = str(
                (state.get("context") or {}).get("source")
                if isinstance(state.get("context"), dict)
                else ""
            )
            skip_inbox = bool(
                (state.get("context") or {}).get("skip_inbox_email")
                if isinstance(state.get("context"), dict)
                else False
            ) or ctx_src == "task_dispatch_issue"
            if skip_inbox:
                logs.append(
                    _log_item(
                        "交办联动启动：跳过收件箱自动选信，后续邮件节点走 mock/交办上下文",
                        level="info",
                        node_id=nid,
                        node_type=ntype,
                    )
                )
            else:
                try:
                    items = email_client.list_inbox_emails(
                        unread_only=unread_only,
                        page_size=1,
                        account_email=account_email,
                        owner_id=_resolve_owner_id(state),
                    )
                    if items:
                        email_id = int(items[0]["id"])
                        logs.append(
                            _log_item(
                                f"自动选取收件箱邮件 id={email_id}「{_short(str(items[0].get('subject') or ''))}」",
                                level="info",
                                node_id=nid,
                                node_type=ntype,
                            )
                        )
                    else:
                        logs.append(
                            _log_item(
                                f"收件箱暂无可用邮件（账号={account_email}），后续邮件节点将降级为 mock",
                                level="warning",
                                node_id=nid,
                                node_type=ntype,
                            )
                        )
                except Exception as exc:  # noqa: BLE001
                    logs.append(
                        _log_item(
                            f"拉取收件箱失败，后续邮件节点将降级：{exc}",
                            level="warning",
                            node_id=nid,
                            node_type=ntype,
                        )
                    )
        if email_id is not None:
            ctx["email_id"] = email_id
            try:
                detail = email_client.get_email(email_id, owner_id=_resolve_owner_id(state))
                ctx["email"] = {
                    "id": detail.get("id", email_id),
                    "subject": detail.get("subject"),
                    "sender": detail.get("sender"),
                    "recipients": detail.get("recipients"),
                    "mailbox": detail.get("mailbox") or account_email,
                    "has_attachment": bool(detail.get("attachment_meta")),
                }
                if detail.get("mailbox"):
                    ctx["account_email"] = str(detail.get("mailbox")).strip() or account_email
                logs.append(
                    _log_item(
                        f"已绑定邮件「{_short(str(detail.get('subject') or ''))}」",
                        level="success",
                        node_id=nid,
                        node_type=ntype,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logs.append(
                    _log_item(
                        f"读取邮件详情失败：{exc}",
                        level="warning",
                        node_id=nid,
                        node_type=ntype,
                    )
                )

    elif ntype == "email_recognize":
        email_id = _resolve_email_id(state, config)
        if email_id is None:
            extract = bool(config.get("extract_attachments", True))
            logs = [
                _log_item(
                    f"邮件识别「{label}」完成（提取附件={extract}）【mock：未提供 email_id】",
                    level="warning",
                    node_id=nid,
                    node_type=ntype,
                )
            ]
            ctx["email"] = {"subject": "客户咨询", "has_attachment": extract}
        else:
            try:
                detail = email_client.get_email(email_id, owner_id=_resolve_owner_id(state))
                fast = _is_fast_demo(state)
                if fast:
                    # 答辩快速模式：跳过抽取大模型，仅用邮件元数据 + 轻量规则
                    subject = str(detail.get("subject") or "")
                    sender = str(detail.get("sender") or "")
                    body = str(detail.get("body") or "")
                    extracted = {
                        "sender": sender,
                        "subject": subject,
                        "demands": [subject[:80]] if subject else ["客户询价跟进"],
                        "todos": ["整理报价口径并回复"],
                        "dates": [],
                        "emails": [],
                        "phones": [],
                        "attachments": [],
                        "meeting_hint": False,
                    }
                    mode = "fast_demo"
                else:
                    result = email_client.extract_email(email_id, owner_id=_resolve_owner_id(state))
                    output = result.get("output") or {}
                    extracted = output.get("extract") or {}
                    mode = output.get("mode") or "unknown"
                ctx["email_id"] = email_id
                ctx["email"] = {
                    "id": detail.get("id", email_id),
                    "subject": detail.get("subject"),
                    "sender": detail.get("sender"),
                    "recipients": detail.get("recipients"),
                    "has_attachment": bool(detail.get("attachment_meta")),
                }
                ctx["extract"] = extracted
                ctx["extract_mode"] = mode
                demands = extracted.get("demands") if isinstance(extracted, dict) else None
                demand_hint = ""
                if isinstance(demands, list) and demands:
                    demand_hint = f"；需求={_short(str(demands[0]), 40)}"
                logs = [
                    _log_item(
                        f"邮件识别「{label}」完成（mode={mode}）{demand_hint}",
                        level="success",
                        node_id=nid,
                        node_type=ntype,
                    )
                ]
            except Exception as exc:  # noqa: BLE001
                msg = f"邮件识别「{label}」调用 /email 失败：{exc}"
                if skip_on_fail:
                    logs = [_log_item(msg + "（已跳过）", level="warning", node_id=nid, node_type=ntype)]
                    ctx["email_id"] = email_id
                else:
                    logs = [_log_item(msg, level="error", node_id=nid, node_type=ntype)]
                    return {"logs": logs, "context": ctx, "branch": branch, "status": "failed"}

    elif ntype == "rag_search":
        top_k = int(config.get("top_k") or 5)
        kb_scope = str(config.get("kb_scope") or "default")
        explicit_kb = config.get("knowledge_base_id") or config.get("kb_id")
        try:
            score_threshold = float(config.get("score_threshold") if config.get("score_threshold") is not None else 0.6)
        except (TypeError, ValueError):
            score_threshold = 0.6
        score_threshold = max(0.0, min(1.0, score_threshold))
        search_mode = str(config.get("search_mode") or "hybrid")
        question = _resolve_rag_question(state, config)
        # RAG 失败默认不阻断后续（邮件流程仍可继续）；strict=true 时硬失败
        strict = bool(config.get("strict"))
        skip_on_fail = (not strict) or bool(
            config.get("skip_on_failure") or config.get("continue_on_error")
        )

        try:
            owner_id = _resolve_owner_id(state)
            kb_id = rag_client.resolve_knowledge_base_id(
                kb_scope,
                explicit_id=str(explicit_kb) if explicit_kb else None,
                owner_id=owner_id,
            )
            result = rag_client.search(
                question=question,
                knowledge_base_id=kb_id,
                top_k=top_k,
                search_mode=search_mode,
                score_threshold=score_threshold,
                owner_id=owner_id,
            )
            items = result.get("items") if isinstance(result.get("items"), list) else []
            hits = int(result.get("hit_count") or len(items))
            ctx["rag_hits"] = hits
            ctx["rag_items"] = items
            ctx["rag_question"] = question
            ctx["rag_kb_scope"] = kb_scope
            ctx["rag_knowledge_base_id"] = result.get("knowledge_base_id") or kb_id
            ctx["rag_score_threshold"] = score_threshold
            top_score = items[0].get("score") if items else None
            hint = ""
            if items:
                snip = _short(str(items[0].get("snippet") or items[0].get("content") or ""), 40)
                hint = f"；首条 score={top_score}「{snip}」"
            elif result.get("raw_hit_count"):
                hint = f"；原始命中 {result.get('raw_hit_count')} 条但均低于阈值 {score_threshold}"
            logs = [
                _log_item(
                    f"RAG 检索「{label}」完成（调 /rag/search，scope={kb_scope}，"
                    f"kb={kb_id or '全部'}，阈值={score_threshold}，命中 {hits}/{top_k}）"
                    f" 问句={_short(question, 36)}{hint}",
                    level="success" if hits else "warning",
                    node_id=nid,
                    node_type=ntype,
                )
            ]
        except Exception as exc:  # noqa: BLE001
            msg = f"RAG 检索「{label}」调用 /rag 失败：{exc}"
            if skip_on_fail:
                logs = [
                    _log_item(
                        msg + "（已跳过，后续节点继续）",
                        level="warning",
                        node_id=nid,
                        node_type=ntype,
                    )
                ]
                ctx["rag_hits"] = 0
                ctx["rag_items"] = []
                ctx["rag_question"] = question
                ctx["rag_kb_scope"] = kb_scope
                ctx["rag_score_threshold"] = score_threshold
            else:
                logs = [_log_item(msg, level="error", node_id=nid, node_type=ntype)]
                return {"logs": logs, "context": ctx, "branch": branch, "status": "failed"}

    elif ntype == "rag_optimize":
        state_ctx = state.get("context") or {}
        items = state_ctx.get("rag_items") if isinstance(state_ctx.get("rag_items"), list) else []
        keep = int(config.get("keep") or config.get("top_k") or 5)
        rerank = str(config.get("rerank") or "relevance")
        optimized = list(items)
        if rerank == "recency":
            # 无时间字段时保持原序；有 chunk_index 则近似
            optimized = sorted(
                optimized,
                key=lambda x: int(x.get("chunk_index") or 0) if isinstance(x, dict) else 0,
                reverse=True,
            )
        else:
            optimized = sorted(
                [x for x in optimized if isinstance(x, dict)],
                key=lambda x: float(x.get("score") or 0.0),
                reverse=True,
            )
        optimized = optimized[: max(1, keep)]
        ctx["rag_items"] = optimized
        ctx["rag_hits"] = len(optimized)
        ctx["rag_rerank"] = rerank
        logs = [
            _log_item(
                f"RAG 优化「{label}」完成：策略={rerank}，保留 {len(optimized)} 条"
                + ("（基于上游真实检索结果）" if items else "（上游无命中）"),
                level="success" if optimized else "warning",
                node_id=nid,
                node_type=ntype,
            )
        ]
    elif ntype == "ai_generate":
        tone = str(config.get("tone") or "professional")
        email_id = _resolve_email_id(state, config)
        state_ctx = state.get("context") or {}
        rag_items = state_ctx.get("rag_items") if isinstance(state_ctx.get("rag_items"), list) else []
        if email_id is None:
            logs = [
                _log_item(
                    f"AI 生成「{label}」完成，语气={tone}【mock：未提供 email_id】",
                    level="warning",
                    node_id=nid,
                    node_type=ntype,
                )
            ]
            ctx["draft"] = "尊敬的客户，关于您的问题……（模拟草稿）"
        else:
            try:
                owner_id = _resolve_owner_id(state)
                detail = email_client.get_email(int(email_id), owner_id=owner_id)
                subject = str(detail.get("subject") or "")
                sender = str(detail.get("sender") or "")
                body = str(detail.get("body") or "")

                # 上游 RAG 无命中时，用主题/正文再检索一次（降低阈值），避免草稿空转复述原信
                if not rag_items:
                    try:
                        q = (subject or body[:80] or "办公制度").strip()
                        kb_id = rag_client.resolve_knowledge_base_id("default", owner_id=owner_id)
                        extra = rag_client.search(
                            question=q,
                            knowledge_base_id=kb_id,
                            top_k=5,
                            search_mode="hybrid",
                            score_threshold=0.15,
                            owner_id=owner_id,
                        )
                        rag_items = extra.get("items") if isinstance(extra.get("items"), list) else []
                        if rag_items:
                            ctx["rag_items"] = rag_items
                            ctx["rag_hits"] = len(rag_items)
                            ctx["rag_question"] = q
                    except Exception as rag_exc:  # noqa: BLE001
                        logger.warning("ai_generate fallback RAG failed: %s", rag_exc)

                draft, mode = _compose_workflow_reply(
                    subject=subject,
                    sender=sender,
                    body=body,
                    rag_items=rag_items,
                    tone=tone,
                    force_heuristic=_is_fast_demo(state),
                )
                ctx["email_id"] = email_id
                ctx["draft"] = draft
                ctx["reply_mode"] = mode
                ctx["email"] = {
                    "id": detail.get("id", email_id),
                    "subject": subject,
                    "sender": sender,
                }
                rag_hint = f"，引用知识库 {len(rag_items)} 条" if rag_items else "，上游无 RAG 命中"
                logs = [
                    _log_item(
                        f"AI 生成「{label}」完成（mode={mode}{rag_hint}）：{_short(draft, 60)}",
                        level="success",
                        node_id=nid,
                        node_type=ntype,
                    )
                ]
            except Exception as exc:  # noqa: BLE001
                msg = f"AI 生成「{label}」失败：{exc}"
                if skip_on_fail:
                    logs = [
                        _log_item(
                            msg + "（已跳过，使用占位草稿）",
                            level="warning",
                            node_id=nid,
                            node_type=ntype,
                        )
                    ]
                    ctx["draft"] = "尊敬的客户，关于您的问题……（接口失败占位草稿）"
                    ctx["email_id"] = email_id
                else:
                    logs = [_log_item(msg, level="error", node_id=nid, node_type=ntype)]
                    return {"logs": logs, "context": ctx, "branch": branch, "status": "failed"}

    elif ntype == "human_review":
        state_ctx = state.get("context") or {}
        decision = str(state_ctx.get("__review_decision") or "").strip().lower()
        timeout = config.get("timeout_hours", 24)
        require_reason = bool(config.get("require_reason", True))
        draft = str(state_ctx.get("draft") or "").strip()

        if decision in {"approve", "approved", "通过", "pass"}:
            edited = state_ctx.get("__review_draft")
            if isinstance(edited, str) and edited.strip():
                draft = edited.strip()
                ctx["draft"] = draft
            comment = str(state_ctx.get("__review_comment") or "").strip()
            reviewer = str(state_ctx.get("__reviewer") or "当前用户").strip() or "当前用户"
            branch = "通过"
            ctx["review"] = "approved"
            ctx["review_comment"] = comment
            ctx["reviewer"] = reviewer
            # 清理一次性恢复标记，避免下游误读
            ctx["__review_decision"] = None
            ctx["__review_draft"] = None
            ctx["__review_comment"] = None
            logs = [
                _log_item(
                    f"人工审核「{label}」：{reviewer} 已通过"
                    + (f"（意见：{_short(comment, 40)}）" if comment else ""),
                    level="success",
                    node_id=nid,
                    node_type=ntype,
                )
            ]
        elif decision in {"reject", "rejected", "驳回", "deny"}:
            comment = str(state_ctx.get("__review_comment") or "").strip()
            if require_reason and not comment:
                prev = state_ctx.get("pending_review") if isinstance(state_ctx.get("pending_review"), dict) else {}
                logs = [
                    _log_item(
                        f"人工审核「{label}」驳回失败：驳回原因必填",
                        level="error",
                        node_id=nid,
                        node_type=ntype,
                    )
                ]
                return {
                    "logs": logs,
                    "context": {
                        "pending_review": {
                            **prev,
                            "node_id": nid,
                            "node_label": label,
                            "draft": draft or prev.get("draft") or "",
                            "require_reason": True,
                        }
                    },
                    "branch": branch,
                    "status": "waiting_human",
                }
            reviewer = str(state_ctx.get("__reviewer") or "当前用户").strip() or "当前用户"
            branch = "驳回"
            ctx["review"] = "rejected"
            ctx["review_comment"] = comment
            ctx["reviewer"] = reviewer
            ctx["__review_decision"] = None
            ctx["__review_draft"] = None
            ctx["__review_comment"] = None
            logs = [
                _log_item(
                    f"人工审核「{label}」：{reviewer} 已驳回（原因：{_short(comment or '未填写', 40)}）",
                    level="warning",
                    node_id=nid,
                    node_type=ntype,
                )
            ]
        else:
            # 首次到达：暂停等待人工确认
            email_meta = state_ctx.get("email") if isinstance(state_ctx.get("email"), dict) else {}
            ctx["pending_review"] = {
                "node_id": nid,
                "node_label": label,
                "draft": draft,
                "email_id": state_ctx.get("email_id") or email_meta.get("id"),
                "email_subject": email_meta.get("subject"),
                "timeout_hours": timeout,
                "require_reason": require_reason,
            }
            logs = [
                _log_item(
                    f"人工审核「{label}」：等待确认邮件回复草稿（可修改后通过/驳回）",
                    level="warning",
                    node_id=nid,
                    node_type=ntype,
                )
            ]
            return {
                "logs": logs,
                "context": ctx,
                "branch": branch,
                "status": "waiting_human",
            }
    elif ntype == "condition":
        branch = str(config.get("default_branch") or "通过")
        logs = [
            _log_item(
                f"条件分支「{label}」选择：{branch}【mock】",
                node_id=nid,
                node_type=ntype,
            )
        ]
    elif ntype == "delay":
        logs = [
            _log_item(
                f"延时等待「{label}」已跳过【mock】",
                node_id=nid,
                node_type=ntype,
            )
        ]
    elif ntype == "auto_send":
        state_ctx = state.get("context") or {}
        draft = str(state_ctx.get("draft") or "").strip()
        email_meta = state_ctx.get("email") if isinstance(state_ctx.get("email"), dict) else {}
        subject = str(email_meta.get("subject") or "工作流自动回复")
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"
        recipients = str(email_meta.get("sender") or "unknown@example.com")
        sender = str(email_meta.get("recipients") or "workflow@aiagent.com")
        if not draft:
            logs = [
                _log_item(
                    f"自动发送「{label}」跳过：上下文无草稿【mock】",
                    level="warning",
                    node_id=nid,
                    node_type=ntype,
                )
            ]
        else:
            try:
                created = email_client.create_sent_draft(
                    subject=subject,
                    sender=sender,
                    recipients=recipients,
                    body=draft,
                    mailbox=_resolve_account_email(state),
                    owner_id=_resolve_owner_id(state),
                )
                ctx["sent"] = True
                ctx["sent_email_id"] = created.get("id")
                logs = [
                    _log_item(
                        f"自动发送「{label}」：已写入发件箱 id={created.get('id')}（邮件模块暂无独立 SMTP）",
                        level="success",
                        node_id=nid,
                        node_type=ntype,
                    )
                ]
            except Exception as exc:  # noqa: BLE001
                msg = f"自动发送「{label}」写入发件箱失败：{exc}"
                if skip_on_fail:
                    logs = [_log_item(msg + "（已跳过）", level="warning", node_id=nid, node_type=ntype)]
                    ctx["sent"] = False
                else:
                    logs = [_log_item(msg, level="error", node_id=nid, node_type=ntype)]
                    return {"logs": logs, "context": ctx, "branch": branch, "status": "failed"}

    elif ntype == "archive":
        email_id = _resolve_email_id(state, config)
        if email_id is None:
            logs = [
                _log_item(
                    f"归档「{label}」完成【mock：未提供 email_id】",
                    level="warning",
                    node_id=nid,
                    node_type=ntype,
                )
            ]
            ctx["archived"] = True
        else:
            try:
                updated = email_client.archive_email(email_id, owner_id=_resolve_owner_id(state))
                ctx["email_id"] = email_id
                ctx["archived"] = True
                ctx["email"] = {
                    "id": updated.get("id", email_id),
                    "subject": updated.get("subject"),
                    "folder": updated.get("folder"),
                    "status": updated.get("status"),
                }
                logs = [
                    _log_item(
                        f"归档「{label}」完成（PATCH /email/{email_id} → archived）",
                        level="success",
                        node_id=nid,
                        node_type=ntype,
                    )
                ]
            except Exception as exc:  # noqa: BLE001
                msg = f"归档「{label}」调用 /email 失败：{exc}"
                if skip_on_fail:
                    logs = [_log_item(msg + "（已跳过）", level="warning", node_id=nid, node_type=ntype)]
                    ctx["archived"] = False
                else:
                    logs = [_log_item(msg, level="error", node_id=nid, node_type=ntype)]
                    return {"logs": logs, "context": ctx, "branch": branch, "status": "failed"}
    else:
        logs = [
            _log_item(
                f"执行节点「{label}」({ntype})【mock】",
                node_id=nid,
                node_type=ntype,
            )
        ]

    return {
        "logs": logs,
        "context": ctx,
        "branch": branch,
        "status": state.get("status") or "running",
    }


def _find_starts(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[str]:
    targets = {str(e.get("target")) for e in edges if e.get("target")}
    starts = [str(n["id"]) for n in nodes if str(n["id"]) not in targets]
    if starts:
        return starts
    for n in nodes:
        if _node_type(n) == "trigger":
            return [str(n["id"])]
    return [str(nodes[0]["id"])] if nodes else []


def _outgoing(edges: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    return [e for e in edges if str(e.get("source")) == source]


def _sanitize_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    node_ids = {str(n.get("id")) for n in nodes if n.get("id") is not None}
    clean_nodes = [n for n in nodes if n.get("id") is not None]

    clean_edges: list[dict[str, Any]] = []
    for edge in edges:
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        if source not in node_ids or target not in node_ids:
            warnings.append(f"忽略无效连线 {source or '?'} → {target or '?'}")
            continue
        if source == target:
            warnings.append(f"忽略自环连线 {source}")
            continue
        clean_edges.append(edge)

    return clean_nodes, clean_edges, warnings


# 人工审核暂停态（内存 + 磁盘）；resume 后清除
_PENDING_RUNS: dict[str, dict[str, Any]] = {}
_PENDING_LOADED = False


def _ensure_pending_loaded() -> None:
    global _PENDING_LOADED
    if _PENDING_LOADED:
        return
    with _PENDING_LOCK:
        if _PENDING_LOADED:
            return
        try:
            if _PENDING_FILE.is_file():
                raw = json.loads(_PENDING_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for key, value in raw.items():
                        if isinstance(key, str) and isinstance(value, dict):
                            _PENDING_RUNS[key] = value
        except Exception:  # noqa: BLE001
            # 损坏的缓存文件不影响主流程
            pass
        _PENDING_LOADED = True


def _persist_pending_runs() -> None:
    try:
        _PENDING_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _PENDING_FILE.with_suffix(".tmp")
        with _PENDING_LOCK:
            payload = dict(_PENDING_RUNS)
        tmp.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(_PENDING_FILE)
    except Exception:  # noqa: BLE001
        pass


def get_pending_run(task_id: str) -> dict[str, Any] | None:
    _ensure_pending_loaded()
    return _PENDING_RUNS.get(task_id)


def _set_pending_run(task_id: str, payload: dict[str, Any]) -> None:
    _ensure_pending_loaded()
    with _PENDING_LOCK:
        _PENDING_RUNS[task_id] = payload
    _persist_pending_runs()


def _pop_pending_run(task_id: str) -> dict[str, Any] | None:
    _ensure_pending_loaded()
    with _PENDING_LOCK:
        pending = _PENDING_RUNS.pop(task_id, None)
    if pending is not None:
        _persist_pending_runs()
    return pending


def build_and_run_workflow(
    *,
    name: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    initial_context: dict[str, Any] | None = None,
    start_node: str | None = None,
    prior_logs: list[dict[str, Any]] | None = None,
    task_id: str | None = None,
    workflow_id: str | None = None,
) -> dict[str, Any]:
    task_id = task_id or f"task_{uuid4().hex[:10]}"
    boot_logs: list[dict[str, Any]] = list(prior_logs or [])
    log_ctx = {"task_id": task_id, "workflow_id": workflow_id}

    nodes, edges, warnings = _sanitize_graph(nodes, edges)
    for warning in warnings:
        boot_logs.append(_log_item(warning, level="warning", **log_ctx))

    if not nodes:
        return {
            "task_id": task_id,
            "agent": "workflow_agent",
            "status": "failed",
            "output": {
                "name": name,
                "logs": boot_logs + [_log_item("画布没有节点，无法运行", level="error")],
            },
            "artifacts": [],
            "next_action": None,
        }

    node_map = {str(n["id"]): n for n in nodes}
    starts = _find_starts(nodes, edges)
    entry = start_node if start_node and start_node in node_map else starts[0]

    graph: StateGraph = StateGraph(WorkflowRunState)

    def make_handler(node: dict[str, Any]) -> Callable[[WorkflowRunState], dict[str, Any]]:
        def _handler(state: WorkflowRunState) -> dict[str, Any]:
            return _run_step(node, state)

        return _handler

    for nid, node in node_map.items():
        graph.add_node(nid, make_handler(node))

    if not start_node and len(starts) > 1:
        boot_logs.append(
            _log_item(
                f"检测到多个起点 {starts}，仅从「{_node_label(node_map[starts[0]])}」开始",
                level="warning",
            )
        )
    graph.add_edge(START, entry)

    conditional_sources: set[str] = set()
    for nid in node_map:
        outs = _outgoing(edges, nid)
        is_human = _node_type(node_map[nid]) == "human_review"

        if not outs:
            # 人工审核无出边：等待时 END，通过后也 END
            if is_human:
                conditional_sources.add(nid)

                def make_wait_router() -> Callable[[WorkflowRunState], str]:
                    def _router(state: WorkflowRunState) -> str:
                        if state.get("status") == "waiting_human":
                            return "__wait__"
                        return "__done__"

                    return _router

                graph.add_conditional_edges(
                    nid,
                    make_wait_router(),
                    {"__wait__": END, "__done__": END},
                )
            else:
                graph.add_edge(nid, END)
            continue

        if len(outs) > 1 or is_human:
            mapping: dict[str, str] = {}
            for index, edge in enumerate(outs):
                raw_label = edge.get("label")
                label = str(raw_label).strip() if raw_label not in (None, "") else f"分支{index + 1}"
                key = label
                suffix = 2
                while key in mapping:
                    key = f"{label}_{suffix}"
                    suffix += 1
                mapping[key] = str(edge["target"])

            if not any(e.get("label") not in (None, "") for e in outs) and len(outs) > 1:
                boot_logs.append(
                    _log_item(
                        f"节点「{_node_label(node_map[nid])}」有多条无标签出边，已按条件分支处理（默认走第一条）",
                        level="warning",
                        node_id=nid,
                    )
                )

            conditional_sources.add(nid)
            default_key = next(iter(mapping.keys()))
            path_map: dict[str, Any] = {**mapping, "__wait__": END}

            def make_router(
                m: dict[str, str] = mapping,
                fallback_key: str = default_key,
                human: bool = is_human,
            ) -> Callable[[WorkflowRunState], str]:
                def _router(state: WorkflowRunState) -> str:
                    if human and state.get("status") == "waiting_human":
                        return "__wait__"
                    choice = state.get("branch") or ""
                    return choice if choice in m else fallback_key

                return _router

            graph.add_conditional_edges(nid, make_router(), path_map)
        else:
            graph.add_edge(nid, str(outs[0]["target"]))

    seed_ctx: dict[str, Any] = dict(initial_context or {})
    # 清理 None 标记
    seed_ctx = {k: v for k, v in seed_ctx.items() if v is not None}

    if not prior_logs:
        if seed_ctx.get("email_id") is not None:
            boot_logs.append(
                _log_item(
                    f"运行上下文 email_id={seed_ctx.get('email_id')}",
                    level="info",
                    **log_ctx,
                )
            )
        boot_logs.append(_log_item(f"开始执行流程「{name}」，节点 {len(nodes)} 个", **log_ctx))
    elif start_node:
        boot_logs.append(
            _log_item(
                f"自人工审核节点「{_node_label(node_map[entry])}」恢复执行",
                level="info",
                node_id=entry,
                node_type="human_review",
            )
        )

    initial: WorkflowRunState = {
        "logs": boot_logs,
        "context": seed_ctx,
        "branch": str(seed_ctx.get("branch") or "通过"),
        "status": "running",
    }

    try:
        compiled = graph.compile()
        final = compiled.invoke(initial)
        logs = list(final.get("logs") or [])
        status = str(final.get("status") or "success")
        output_ctx = dict(final.get("context") or {})

        if status == "waiting_human":
            pending = output_ctx.get("pending_review") if isinstance(output_ctx.get("pending_review"), dict) else {}
            paused_node = str(pending.get("node_id") or entry)
            draft_text = str(pending.get("draft") or output_ctx.get("draft") or "")
            email_meta = output_ctx.get("email") if isinstance(output_ctx.get("email"), dict) else {}
            source_email_id = pending.get("email_id") or output_ctx.get("email_id") or email_meta.get("id")
            try:
                source_email_id_int = int(source_email_id) if source_email_id is not None else None
            except (TypeError, ValueError):
                source_email_id_int = None

            subject = str(pending.get("email_subject") or email_meta.get("subject") or "工作流回复草稿")
            if not subject.lower().startswith("re:"):
                subject = f"Re: {subject}"
            recipients = str(email_meta.get("sender") or "unknown@example.com")
            sender = str(email_meta.get("recipients") or "workflow@aiagent.com")

            draft_email_id = None
            try:
                created = email_client.create_review_draft(
                    subject=subject,
                    sender=sender,
                    recipients=recipients,
                    body=draft_text,
                    task_id=task_id,
                    source_email_id=source_email_id_int,
                    mailbox=str(
                        output_ctx.get("account_email")
                        or email_meta.get("mailbox")
                        or ""
                    ).strip()
                    or None,
                    owner_id=str(output_ctx.get("owner_id") or ""),
                    workflow_id=str(workflow_id or output_ctx.get("workflow_id") or "") or None,
                )
                draft_email_id = created.get("id")
                pending = {
                    **pending,
                    "draft_email_id": draft_email_id,
                    "draft": draft_text,
                    "email_id": source_email_id_int,
                    "email_subject": pending.get("email_subject") or email_meta.get("subject"),
                }
                output_ctx["pending_review"] = pending
                output_ctx["draft_email_id"] = draft_email_id
                logs.append(
                    _log_item(
                        f"已将待审核回复写入邮件草稿箱 id={draft_email_id}（请到邮件模块「草稿箱」核对）",
                        level="warning",
                        node_id=paused_node,
                        node_type="human_review",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logs.append(
                    _log_item(
                        f"写入邮件草稿箱失败，仍可在工作流面板审核：{exc}",
                        level="warning",
                        node_id=paused_node,
                        node_type="human_review",
                    )
                )

            if not str(output_ctx.get("pc_notify_owner_id") or "").strip():
                output_ctx["pc_notify_owner_id"] = str(output_ctx.get("owner_id") or "")

            _set_pending_run(
                task_id,
                {
                    "task_id": task_id,
                    "workflow_id": workflow_id,
                    "name": name,
                    "nodes": nodes,
                    "edges": edges,
                    "context": output_ctx,
                    "logs": logs,
                    "paused_node_id": paused_node,
                },
            )
            next_action = {
                "type": "human_review",
                "task_id": task_id,
                "node_id": paused_node,
                "draft": draft_text,
                "email_id": source_email_id_int,
                "email_subject": pending.get("email_subject"),
                "draft_email_id": draft_email_id,
                "require_reason": bool(pending.get("require_reason", True)),
                "review_in": "email",
                "email_path": "/email?folder=drafts",
            }
            return {
                "task_id": task_id,
                "agent": "workflow_agent",
                "status": "waiting_human",
                "output": {
                    "name": name,
                    "start_nodes": [entry],
                    "conditional_sources": sorted(conditional_sources),
                    "context": output_ctx,
                    "logs": logs,
                    "pending_review": pending,
                },
                "artifacts": (
                    [{"name": f"draft_email_{draft_email_id}", "url": "/email?folder=drafts"}]
                    if draft_email_id is not None
                    else []
                ),
                "next_action": next_action,
            }

        if status != "failed":
            logs.append(_log_item(f"流程「{name}」执行完成", level="success"))
            status = "success"
        else:
            logs.append(_log_item(f"流程「{name}」执行结束（存在失败节点）", level="error"))
    except Exception as exc:  # noqa: BLE001
        logs = list(initial["logs"])
        logs.append(_log_item(f"流程执行失败：{exc}", level="error"))
        status = "failed"
        output_ctx = seed_ctx

    _pop_pending_run(task_id)

    artifacts: list[dict[str, str]] = []
    draft = output_ctx.get("draft")
    if isinstance(draft, str) and draft.strip():
        artifacts.append({"name": "reply_draft.txt", "url": ""})

    return {
        "task_id": task_id,
        "agent": "workflow_agent",
        "status": status,
        "output": {
            "name": name,
            "start_nodes": [entry],
            "conditional_sources": sorted(conditional_sources),
            "context": {k: v for k, v in output_ctx.items() if not str(k).startswith("__")},
            "logs": logs,
        },
        "artifacts": artifacts,
        "next_action": None,
    }


def resume_workflow_review(
    *,
    task_id: str,
    decision: str,
    draft: str | None = None,
    comment: str | None = None,
    reviewer: str | None = None,
    pending: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if pending is None:
        pending = get_pending_run(task_id)
    if not pending:
        raise KeyError("待审核任务不存在或已过期，请重新运行流程")

    decision_norm = (decision or "").strip().lower()
    if decision_norm in {"approve", "approved", "通过", "pass"}:
        decision_norm = "approve"
    elif decision_norm in {"reject", "rejected", "驳回", "deny"}:
        decision_norm = "reject"
    else:
        raise ValueError("decision 须为 approve 或 reject")

    ctx = dict(pending.get("context") or {})
    pending_review = ctx.get("pending_review") if isinstance(ctx.get("pending_review"), dict) else {}
    draft_email_id = pending_review.get("draft_email_id") or ctx.get("draft_email_id")

    # 优先使用调用方传入的草稿；否则回读邮件草稿箱正文（去掉工作流标记段）
    final_draft = draft
    if final_draft is None and draft_email_id is not None:
        try:
            detail = email_client.get_email(
                int(draft_email_id), owner_id=str(ctx.get("owner_id") or "")
            )
            body = str(detail.get("body") or "")
            marker = "\n\n---\n[AI办公·工作流待审核]"
            if marker in body:
                body = body.split(marker, 1)[0].rstrip()
            final_draft = body
        except Exception:  # noqa: BLE001
            final_draft = str(pending_review.get("draft") or ctx.get("draft") or "")

    ctx["__review_decision"] = decision_norm
    if final_draft is not None:
        ctx["__review_draft"] = final_draft
        ctx["draft"] = final_draft
    if comment is not None:
        ctx["__review_comment"] = comment
    if reviewer:
        ctx["__reviewer"] = reviewer
    ctx.pop("pending_review", None)

    # 同步更新邮件草稿箱展示态：待审核 → 已通过 / 已驳回
    if draft_email_id is not None:
        try:
            email_client.mark_review_draft_resolved(
                email_id=int(draft_email_id),
                decision=decision_norm,
                draft_body=str(final_draft or ""),
                task_id=task_id,
                owner_id=str(ctx.get("owner_id") or ""),
                workflow_id=str(pending.get("workflow_id") or ctx.get("workflow_id") or "") or None,
                comment=comment,
            )
        except Exception:  # noqa: BLE001
            pass

    return build_and_run_workflow(
        name=str(pending.get("name") or "未命名流程"),
        nodes=list(pending.get("nodes") or []),
        edges=list(pending.get("edges") or []),
        initial_context=ctx,
        start_node=str(pending.get("paused_node_id") or ""),
        prior_logs=list(pending.get("logs") or []),
        task_id=task_id,
        workflow_id=pending.get("workflow_id"),
    )
