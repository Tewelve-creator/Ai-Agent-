from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import re
from datetime import datetime
from typing import Any, TypedDict
from urllib.parse import quote
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.agents.orchestrator import email_client
from app.agents.orchestrator import rag_client
from app.services.llm_service import chat_json, llm_configured

logger = logging.getLogger("app.agent.orchestrator")

# 仅 mock 名单，不真实调用其他成员接口
MOCK_AGENTS: list[dict[str, str]] = [
    {"id": "email_agent", "name": "邮件 Agent", "owner": "张博洋", "desc": "邮件理解与发送"},
    {"id": "rag_agent", "name": "RAG Agent", "owner": "周生栋", "desc": "知识库检索"},
    {"id": "excel_agent", "name": "Excel Agent", "owner": "王瑞", "desc": "表格分析"},
    {"id": "ppt_agent", "name": "PPT Agent", "owner": "梁孟帅", "desc": "演示文稿生成"},
    {"id": "browser_agent", "name": "浏览器 Agent", "owner": "周生栋", "desc": "网页操作"},
    {"id": "calendar_agent", "name": "日程 Agent", "owner": "张博洋", "desc": "日程安排"},
    {"id": "attendance_agent", "name": "考勤 Agent", "owner": "考勤组", "desc": "打卡查询与统计"},
]


class OrchestratorState(TypedDict):
    task: str
    plan: list[str]
    selected_agents: list[dict[str, str]]
    step_logs: list[dict[str, Any]]
    result: str
    owner_id: str
    file_id: str
    email_id: int | None
    excel_result: dict[str, Any]
    ppt_result: dict[str, Any]
    email_result: dict[str, Any]
    rag_result: dict[str, Any]
    planner_source: str
    inquiry_synthesis: dict[str, Any]


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _pick_agents(task: str) -> list[dict[str, str]]:
    text = task.lower()
    picked: list[dict[str, str]] = []

    def add(agent_id: str) -> None:
        for agent in MOCK_AGENTS:
            if agent["id"] == agent_id and agent not in picked:
                picked.append(agent)

    if any(k in text for k in ("邮件", "email", "回复", "收件")):
        add("email_agent")
    if any(k in text for k in ("知识", "rag", "检索", "文档", "制度", "报价", "条款", "交付")):
        add("rag_agent")
    if any(k in text for k in ("excel", "表格", "销售数据", "统计表", "销售表")):
        add("excel_agent")
    if any(k in text for k in ("数据", "分析", "对照", "核对", "库存", "业绩")) and any(
        k in text for k in ("excel", "表格", "销售", "报表", "统计")
    ):
        add("excel_agent")
    if any(k in text for k in ("询价", "客户邮件", "询价邮件")):
        add("email_agent")
    if any(k in text for k in ("ppt", "汇报", "演示", "幻灯")):
        add("ppt_agent")
    if any(k in text for k in ("网页", "浏览器", "抓取", "打开")):
        add("browser_agent")
    if any(k in text for k in ("日程", "会议", "日历", "预约")):
        add("calendar_agent")
    if any(k in text for k in ("考勤", "打卡", "迟到", "早退", "签到", "签退", "补卡", "工时")):
        add("attendance_agent")

    # 默认协同组合，便于演示
    if not picked:
        add("rag_agent")
        add("email_agent")

    return picked


PLANNER_SYSTEM = (
    "你是企业办公系统的多 Agent 编排规划器。"
    "根据用户任务，从下列 Agent 中挑选需要的（可多选，按执行顺序排列）："
    "email_agent, rag_agent, excel_agent, ppt_agent, browser_agent, calendar_agent, attendance_agent。"
    "只返回 JSON，格式："
    '{"agents":["rag_agent","email_agent"],"reason":"一句话说明"}'
    "。不要输出 markdown 或其它文字。"
)

_VALID_AGENT_IDS = {a["id"] for a in MOCK_AGENTS}


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _parse_planner_json(raw: str) -> list[str] | None:
    text = (raw or "").strip()
    if not text:
        return None
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(agents, list):
        return None
    picked = [str(a).strip() for a in agents if str(a).strip() in _VALID_AGENT_IDS]
    return picked or None


def _pick_agents_llm(task: str) -> list[dict[str, str]] | None:
    if not llm_configured():
        return None
    try:
        raw = _run_async(chat_json(task, system=PLANNER_SYSTEM))
        ids = _parse_planner_json(raw)
        if not ids:
            return None
        agents: list[dict[str, str]] = []
        for agent_id in ids:
            for agent in MOCK_AGENTS:
                if agent["id"] == agent_id and agent not in agents:
                    agents.append(agent)
        return agents or None
    except Exception as exc:  # noqa: BLE001
        logger.warning("LLM planner failed, fallback to rules: %s", exc)
        return None


def planner(state: OrchestratorState) -> dict[str, Any]:
    task = state["task"]
    selected = _pick_agents_llm(task)
    planner_source = "llm"
    if not selected:
        selected = _pick_agents(task)
        planner_source = "rules"
    plan = [
        f"识别任务：{task}",
        f"选择专业 Agent：{', '.join(a['name'] for a in selected)}",
        f"规划来源：{'LLM 智能规划' if planner_source == 'llm' else '关键词规则兜底'}",
        "真实调用邮件 / RAG / Excel / PPT 模块接口",
        "汇总各 Agent 输出并生成最终答复",
    ]
    logs = [
        {
            "time": _now(),
            "level": "info",
            "message": f"规划完成（{planner_source}），拟协同 {len(selected)} 个 Agent",
        }
    ]
    return {
        "plan": plan,
        "selected_agents": selected,
        "step_logs": logs,
        "planner_source": planner_source,
    }


def _call_excel(state: OrchestratorState, agent: dict[str, str], logs: list[dict[str, Any]]) -> dict[str, Any]:
    from app.agents.orchestrator import excel_ppt_client

    owner_id = (state.get("owner_id") or "").strip()
    file_id = (state.get("file_id") or "").strip()
    if not owner_id:
        logs.append(
            {
                "time": _now(),
                "level": "warning",
                "agent": agent["id"],
                "message": f"{agent['name']} 缺少 owner_id，降级 mock",
            }
        )
        return {"mock": True}
    if not file_id:
        logs.append(
            {
                "time": _now(),
                "level": "warning",
                "agent": agent["id"],
                "message": f"{agent['name']} 未提供 file_id，降级 mock（可在 /agents/run 传入 file_id）",
            }
        )
        return {"mock": True, "reason": "missing_file_id"}

    logs.append(
        {
            "time": _now(),
            "level": "info",
            "agent": agent["id"],
            "message": f"调度 {agent['name']}：POST /excel/agent action=insight file_id={file_id}",
        }
    )
    result = excel_ppt_client.excel_agent(
        owner_id=owner_id,
        action="insight",
        params={"file_id": file_id},
    )
    status = result.get("status") or "unknown"
    output = result.get("output") or {}
    if status != "success":
        logs.append(
            {
                "time": _now(),
                "level": "error",
                "agent": agent["id"],
                "message": f"{agent['name']} 失败：{output.get('error') or status}",
            }
        )
        return {"status": status, "output": output}

    facts = output.get("facts") or {}
    row_count = facts.get("row_count") or output.get("row_count")
    col_count = facts.get("col_count") or output.get("col_count")
    logs.append(
        {
            "time": _now(),
            "level": "success",
            "agent": agent["id"],
            "message": f"{agent['name']} 洞察完成：{row_count} 行 × {col_count} 列，已提取区域/销售等指标",
        }
    )
    return {"status": "success", "output": output, "file_id": file_id}


def _call_ppt(
    state: OrchestratorState,
    agent: dict[str, str],
    logs: list[dict[str, Any]],
    excel_out: dict[str, Any] | None,
) -> dict[str, Any]:
    from app.agents.orchestrator import excel_ppt_client

    owner_id = (state.get("owner_id") or "").strip()
    task = state.get("task") or "销售汇报"
    if not owner_id:
        logs.append(
            {
                "time": _now(),
                "level": "warning",
                "agent": agent["id"],
                "message": f"{agent['name']} 缺少 owner_id，降级 mock",
            }
        )
        return {"mock": True}

    reference_text = f"汇报任务：{task}"
    if excel_out and excel_out.get("status") == "success":
        out = excel_out.get("output") or {}
        report = (out.get("report") or "").strip()
        sections = out.get("sections") or []
        parts: list[str] = []
        if report:
            parts.append(report)
        if sections:
            parts.append("分析要点：\n" + "\n".join(f"- {s}" for s in sections))
        if parts:
            reference_text = "\n\n".join(parts)

    title = "销售数据汇报" if any(k in task for k in ("销售", "表格", "数据", "ppt", "PPT")) else task[:40]
    logs.append(
        {
            "time": _now(),
            "level": "info",
            "agent": agent["id"],
            "message": f"调度 {agent['name']}：POST /ppt/generate title={title}（基于 Excel 洞察，跳过外网配图）",
        }
    )
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                excel_ppt_client.generate_ppt,
                owner_id=owner_id,
                title=title,
                pages=6,
                style="科技蓝",
                reference_text=reference_text,
                with_images=False,
            )
            data = future.result(timeout=45)
    except concurrent.futures.TimeoutError:
        logs.append(
            {
                "time": _now(),
                "level": "warning",
                "agent": agent["id"],
                "message": f"{agent['name']} 生成超时（45s），降级 mock",
            }
        )
        return {"mock": True, "reason": "ppt_timeout"}
    except Exception as exc:  # noqa: BLE001
        logs.append(
            {
                "time": _now(),
                "level": "error",
                "agent": agent["id"],
                "message": f"{agent['name']} 调用失败：{exc}",
            }
        )
        return {"status": "error", "error": str(exc), "mock": True}

    filename = data.get("filename") or "generated.pptx"
    download = data.get("download_url") or ""
    logs.append(
        {
            "time": _now(),
            "level": "success",
            "agent": agent["id"],
            "message": f"{agent['name']} 已生成 {filename}"
            + (f"，下载 {download}" if download else ""),
        }
    )
    return {"status": "success", "output": data, "filename": filename, "download_url": download}


def _call_email(state: OrchestratorState, agent: dict[str, str], logs: list[dict[str, Any]]) -> dict[str, Any]:
    owner_id = (state.get("owner_id") or "").strip()
    email_id = state.get("email_id")
    if email_id is None:
        try:
            items = email_client.list_inbox_emails(
                unread_only=False,
                page_size=10,
                owner_id=owner_id,
            )
            preferred = None
            for it in items:
                blob = f"{it.get('subject') or ''} {it.get('category') or ''} {it.get('snippet') or ''}"
                if any(k in blob for k in ("询价", "报价", "inquiry", "quote")):
                    preferred = int(it["id"])
                    break
            if preferred is not None:
                email_id = preferred
                logs.append(
                    {
                        "time": _now(),
                        "level": "info",
                        "agent": agent["id"],
                        "message": f"自动选取询价邮件 id={email_id} 进行理解",
                    }
                )
            elif items:
                email_id = int(items[0]["id"])
                logs.append(
                    {
                        "time": _now(),
                        "level": "info",
                        "agent": agent["id"],
                        "message": f"自动选取收件箱邮件 id={email_id} 进行理解",
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logs.append(
                {
                    "time": _now(),
                    "level": "warning",
                    "agent": agent["id"],
                    "message": f"{agent['name']} 拉取收件箱失败，降级 mock：{exc}",
                }
            )
            return {"mock": True, "reason": "no_email"}

    if email_id is None:
        logs.append(
            {
                "time": _now(),
                "level": "warning",
                "agent": agent["id"],
                "message": f"{agent['name']} 无可用邮件，降级 mock（可传 email_id）",
            }
        )
        return {"mock": True, "reason": "missing_email_id"}

    logs.append(
        {
            "time": _now(),
            "level": "info",
            "agent": agent["id"],
            "message": f"调度 {agent['name']}：POST /email/{email_id}/extract + reply",
        }
    )
    try:
        extract_payload = email_client.extract_email(int(email_id), owner_id=owner_id)
        extract_data = extract_payload.get("data") if isinstance(extract_payload.get("data"), dict) else {}
        reply_payload = email_client.reply_email(int(email_id), owner_id=owner_id)
        reply_data = reply_payload.get("data") if isinstance(reply_payload.get("data"), dict) else {}
        draft = str(reply_data.get("draft") or reply_data.get("reply") or "").strip()
        subject = str(extract_data.get("subject") or "")
        logs.append(
            {
                "time": _now(),
                "level": "success",
                "agent": agent["id"],
                "message": f"{agent['name']} 完成：邮件「{subject[:24]}」已生成回复草稿",
            }
        )
        return {
            "status": "success",
            "email_id": int(email_id),
            "extract": extract_data,
            "draft": draft,
            "subject": subject,
        }
    except Exception as exc:  # noqa: BLE001
        logs.append(
            {
                "time": _now(),
                "level": "error",
                "agent": agent["id"],
                "message": f"{agent['name']} 调用失败：{exc}",
            }
        )
        return {"status": "error", "error": str(exc)}


def _call_rag(state: OrchestratorState, agent: dict[str, str], logs: list[dict[str, Any]]) -> dict[str, Any]:
    owner_id = (state.get("owner_id") or "").strip()
    task = state.get("task") or ""
    question = _rag_search_query(task)
    logs.append(
        {
            "time": _now(),
            "level": "info",
            "agent": agent["id"],
            "message": f"调度 {agent['name']}：POST /rag/search q={question[:32]}",
        }
    )
    try:
        scope = "pricing" if _is_inquiry_combo_task(task) else "default"
        kb_id = rag_client.resolve_knowledge_base_id(scope, owner_id=owner_id or None)
        if not kb_id and scope == "pricing":
            kb_id = rag_client.resolve_knowledge_base_id("default", owner_id=owner_id or None)
        data = rag_client.search(
            question=question,
            knowledge_base_id=kb_id,
            top_k=5,
            owner_id=owner_id or None,
        )
        items = data.get("items") if isinstance(data.get("items"), list) else []
        hit_count = int(data.get("hit_count") or len(items))
        top_title = ""
        if items and isinstance(items[0], dict):
            top_title = str(items[0].get("title") or items[0].get("content") or "")[:40]
        logs.append(
            {
                "time": _now(),
                "level": "success",
                "agent": agent["id"],
                "message": f"{agent['name']} 检索完成：命中 {hit_count} 条"
                + (f"，首条「{top_title}」" if top_title else ""),
            }
        )
        return {
            "status": "success",
            "question": question,
            "hit_count": hit_count,
            "items": items[:5],
            "knowledge_base_id": data.get("knowledge_base_id"),
        }
    except Exception as exc:  # noqa: BLE001
        logs.append(
            {
                "time": _now(),
                "level": "error",
                "agent": agent["id"],
                "message": f"{agent['name']} 检索失败：{exc}",
            }
        )
        return {"status": "error", "error": str(exc)}


def executor(state: OrchestratorState) -> dict[str, Any]:
    task = state["task"]
    selected = state.get("selected_agents") or []
    logs = list(state.get("step_logs") or [])
    excel_out: dict[str, Any] | None = None
    ppt_out: dict[str, Any] | None = None
    email_out: dict[str, Any] | None = None
    rag_out: dict[str, Any] | None = None
    real_count = 0

    for agent in selected:
        agent_id = agent["id"]
        try:
            if agent_id == "email_agent":
                email_out = _call_email(state, agent, logs)
                if email_out.get("status") == "success":
                    real_count += 1
                elif email_out.get("mock"):
                    logs.append(
                        {
                            "time": _now(),
                            "level": "success",
                            "agent": agent_id,
                            "message": f"{agent['name']} 返回模拟结果：已处理「{task[:24]}」相关子任务",
                        }
                    )
            elif agent_id == "rag_agent":
                rag_out = _call_rag(state, agent, logs)
                if rag_out.get("status") == "success":
                    real_count += 1
                else:
                    logs.append(
                        {
                            "time": _now(),
                            "level": "warning",
                            "agent": agent_id,
                            "message": f"{agent['name']} 降级 mock 参考资料",
                        }
                    )
            elif agent_id == "excel_agent":
                excel_out = _call_excel(state, agent, logs)
                if excel_out.get("status") == "success":
                    real_count += 1
                elif excel_out.get("mock"):
                    logs.append(
                        {
                            "time": _now(),
                            "level": "success",
                            "agent": agent_id,
                            "message": f"{agent['name']} 返回模拟结果：已处理「{task[:24]}」相关子任务",
                        }
                    )
            elif agent_id == "ppt_agent":
                ppt_out = _call_ppt(state, agent, logs, excel_out)
                if ppt_out.get("status") == "success":
                    real_count += 1
                elif ppt_out.get("mock"):
                    logs.append(
                        {
                            "time": _now(),
                            "level": "success",
                            "agent": agent_id,
                            "message": f"{agent['name']} 返回模拟结果：已处理「{task[:24]}」相关子任务",
                        }
                    )
            else:
                logs.append(
                    {
                        "time": _now(),
                        "level": "info",
                        "agent": agent_id,
                        "message": f"调度 {agent['name']}（{agent['owner']}）【mock】",
                    }
                )
                logs.append(
                    {
                        "time": _now(),
                        "level": "success",
                        "agent": agent_id,
                        "message": f"{agent['name']} 返回模拟结果：已处理「{task[:24]}」相关子任务",
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logs.append(
                {
                    "time": _now(),
                    "level": "error",
                    "agent": agent_id,
                    "message": f"{agent['name']} 调用失败：{exc}",
                }
            )

    parts = [a["name"] for a in selected]
    inquiry_pack: dict[str, Any] | None = None
    if _is_inquiry_combo_task(task):
        inquiry_pack = _synthesize_inquiry_response(
            task=task,
            email_out=email_out,
            rag_out=rag_out,
            excel_out=excel_out,
        )

    if inquiry_pack:
        summary = inquiry_pack.get("summary_text") or ""
        logs.append(
            {
                "time": _now(),
                "level": "success",
                "message": "已生成「可对外回复草稿」与「内部风险提示三条」",
            }
        )
    elif real_count:
        summary = (
            f"已完成多 Agent 协同。任务「{task}」经 {'、'.join(parts)} 处理；"
            f"其中 {real_count} 个 Agent 已真实调用模块接口。"
        )
        if ppt_out and ppt_out.get("filename"):
            summary += f" PPT 产物：{ppt_out.get('filename')}。"
        if email_out and email_out.get("draft"):
            summary += " 邮件 Agent 已生成回复草稿。"
        if rag_out and rag_out.get("hit_count"):
            summary += f" RAG 命中 {rag_out.get('hit_count')} 条参考资料。"
    else:
        summary = (
            f"已完成多 Agent 协同（以 mock 为主）。任务「{task}」经 {'、'.join(parts)} 处理后汇总。"
            "传入 file_id / email_id 或配置 LLM 后可真实调用更多 Agent。"
        )
    logs.append({"time": _now(), "level": "success", "message": "汇总完成，生成最终答复"})
    return {
        "step_logs": logs,
        "result": summary,
        "excel_result": excel_out or {},
        "ppt_result": ppt_out or {},
        "email_result": email_out or {},
        "rag_result": rag_out or {},
        "inquiry_synthesis": inquiry_pack or {},
    }


def build_orchestrator():
    graph = StateGraph(OrchestratorState)
    graph.add_node("planner", planner)
    graph.add_node("executor", executor)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", END)
    return graph.compile()


def _agent_output(agent_id: str) -> str:
    return {
        "email_agent": "发送结果",
        "rag_agent": "行业报告与分析方法",
        "excel_agent": "销售数据_202504.xlsx",
        "ppt_agent": "销售分析报告.pptx",
        "browser_agent": "页面采集摘要.md",
        "calendar_agent": "会议日程草稿",
    }.get(agent_id, "中间结果")


def _agent_role(agent_id: str) -> str:
    return {
        "email_agent": "发送结果",
        "rag_agent": "提供行业报告和分析方法",
        "excel_agent": "数据提取与清洗",
        "ppt_agent": "生成演示文稿",
        "browser_agent": "网页信息采集",
        "calendar_agent": "日程冲突检查",
    }.get(agent_id, "子任务处理")


def _build_topology(
    *,
    selected: list[dict[str, str]],
    excel_result: dict[str, Any] | None = None,
    ppt_result: dict[str, Any] | None = None,
    email_result: dict[str, Any] | None = None,
    rag_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建协同流程拓扑：仅展示本次选中的 Agent，执行完成后均为 done。"""
    excel_result = excel_result or {}
    ppt_result = ppt_result or {}
    email_result = email_result or {}
    rag_result = rag_result or {}

    def _agent_status(agent_id: str) -> str:
        if agent_id == "excel_agent":
            return "done" if excel_result.get("status") == "success" else "done"
        if agent_id == "ppt_agent":
            if ppt_result.get("status") == "success":
                return "done"
            if ppt_result.get("mock"):
                return "done"
            return "done"
        return "done"

    def _agent_output_text(agent_id: str) -> str | None:
        if agent_id == "excel_agent" and excel_result.get("status") == "success":
            out = excel_result.get("output") or {}
            facts = out.get("facts") or {}
            rows = facts.get("row_count") or out.get("row_count")
            cols = facts.get("col_count") or out.get("col_count")
            if rows is not None and cols is not None:
                return f"洞察完成 {rows} 行 × {cols} 列"
        if agent_id == "ppt_agent" and ppt_result.get("filename"):
            return str(ppt_result.get("filename"))
        if agent_id == "email_agent" and email_result.get("status") == "success":
            subj = str(email_result.get("subject") or "")
            return f"回复草稿已生成" + (f"（{subj[:20]}）" if subj else "")
        if agent_id == "rag_agent" and rag_result.get("status") == "success":
            return f"命中 {rag_result.get('hit_count', 0)} 条"
        return _agent_output(agent_id)

    nodes: list[dict[str, Any]] = [
        {
            "id": "orchestrator",
            "kind": "orchestrator",
            "name": "总控 Agent",
            "role": "任务分解、调度与结果整合",
            "status": "done",
            "duration": "00:00:15",
            "progress": f"{len(selected)}/{len(selected)}",
            "output": "协同完成",
            "layer": 0,
        }
    ]

    # 分叉拓扑：无依赖的放 layer1；有依赖的挂 layer2（如 PPT←Excel、日程←邮件）
    depends_on = {
        "ppt_agent": "excel_agent",
        "calendar_agent": "email_agent",
    }
    selected_ids = {a["id"] for a in selected}
    roots = [
        a
        for a in selected
        if a["id"] not in depends_on or depends_on[a["id"]] not in selected_ids
    ]
    deps = [
        a
        for a in selected
        if a["id"] in depends_on and depends_on[a["id"]] in selected_ids
    ]

    for agent in roots:
        nodes.append(
            {
                "id": agent["id"],
                "kind": "agent",
                "name": agent["name"],
                "role": _agent_role(agent["id"]),
                "status": _agent_status(agent["id"]),
                "duration": "00:00:08",
                "progress": None,
                "output": _agent_output_text(agent["id"]),
                "layer": 1,
                "owner": agent["owner"],
            }
        )
    for agent in deps:
        nodes.append(
            {
                "id": agent["id"],
                "kind": "agent",
                "name": agent["name"],
                "role": _agent_role(agent["id"]),
                "status": _agent_status(agent["id"]),
                "duration": "00:00:08",
                "progress": None,
                "output": _agent_output_text(agent["id"]),
                "layer": 2,
                "owner": agent["owner"],
            }
        )

    edges: list[dict[str, Any]] = []
    for agent in roots:
        edges.append(
            {
                "id": f"e_orch_{agent['id']}",
                "source": "orchestrator",
                "target": agent["id"],
                "label": "调度",
            }
        )
    for index in range(len(roots) - 1):
        a, b = roots[index], roots[index + 1]
        edges.append(
            {
                "id": f"e_peer_{a['id']}_{b['id']}",
                "source": a["id"],
                "target": b["id"],
                "label": "协同",
                "kind": "peer",
            }
        )
    for agent in deps:
        parent = depends_on[agent["id"]]
        edges.append(
            {
                "id": f"e_dep_{parent}_{agent['id']}",
                "source": parent,
                "target": agent["id"],
                "label": "传递",
            }
        )

    return {"nodes": nodes, "edges": edges}


def _agent_action(agent_id: str) -> str:
    return {
        "email_agent": "邮件识别与草稿生成",
        "rag_agent": "已提供参考资料",
        "excel_agent": "数据提取与清洗",
        "ppt_agent": "幻灯片结构生成",
        "browser_agent": "页面信息采集",
        "calendar_agent": "日程冲突检查与排期",
    }.get(agent_id, "子任务处理")


def _build_timeline(
    *,
    task: str,
    selected: list[dict[str, str]],
    logs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """由编排结果生成协同时间线，不调用其他成员接口。"""
    stamp = logs[0]["time"] if logs else _now()
    items: list[dict[str, Any]] = [
        {
            "time": stamp,
            "title": "任务创建",
            "description": f"Admin 创建了任务：{task[:40]}",
            "actor": "Admin",
            "status": "system",
        },
        {
            "time": stamp,
            "title": "任务分解完成",
            "description": "总控 Agent 已生成执行计划",
            "actor": "总控 Agent",
            "status": "system",
        },
    ]

    for index, agent in enumerate(selected):
        related = [item for item in logs if item.get("agent") == agent["id"]]
        start = next((item for item in related if item.get("level") == "info"), None)
        done = next((item for item in related if item.get("level") == "success"), None)
        start_time = (start or done or {"time": _now()})["time"]
        done_time = (done or start or {"time": _now()})["time"]
        action = _agent_action(agent["id"])

        # 执行完成后全部标记为已完成
        items.append(
            {
                "time": start_time,
                "title": f"{agent['name']} 开始执行",
                "description": action,
                "actor": agent["name"],
                "status": "done",
            }
        )
        items.append(
            {
                "time": done_time,
                "title": f"{agent['name']} 完成",
                "description": (done or {}).get("message") or action,
                "actor": agent["name"],
                "status": "done",
            }
        )

    items.append(
        {
            "time": logs[-1]["time"] if logs else _now(),
            "title": "汇总答复",
            "description": "合并各 Agent 输出，生成最终协同结果",
            "actor": "总控 Agent",
            "status": "done",
        }
    )
    return items


def _rag_search_query(task: str) -> str:
    """从协同任务提取 RAG 检索词。"""
    text = (task or "").strip()
    if not text:
        return "公司制度"
    if _is_inquiry_combo_task(text):
        return "标准版席位年费报价 30席折扣 交付周期 条款"
    if "制度" in text:
        return "公司制度"
    if any(k in text for k in ("报价", "询价", "条款", "交付", "席位")):
        return "产品报价 交付条款 席位折扣"
    if "FAQ" in text.upper():
        return "产品报价"
    return text[:48]


def _is_inquiry_combo_task(task: str) -> bool:
    """邮件 + RAG + Excel 综合询价核对类任务。"""
    text = (task or "").lower()
    has_email = any(k in text for k in ("邮件", "询价", "客户", "回复草稿"))
    has_rag = any(k in text for k in ("知识", "报价", "条款", "交付", "检索", "rag", "制度"))
    has_excel = any(k in text for k in ("表格", "excel", "销售", "库存", "业绩", "对照", "核对", "承诺"))
    return has_email and has_rag and has_excel


def _synthesize_inquiry_response(
    *,
    task: str,
    email_out: dict[str, Any] | None,
    rag_out: dict[str, Any] | None,
    excel_out: dict[str, Any] | None,
) -> dict[str, Any]:
    """汇总：对外回复草稿 + 内部风险提示三条。"""
    email_out = email_out or {}
    rag_out = rag_out or {}
    excel_out = excel_out or {}

    subject = str(email_out.get("subject") or "客户询价邮件")
    extract = email_out.get("extract") if isinstance(email_out.get("extract"), dict) else {}
    customer_need = str(extract.get("summary") or extract.get("intent") or "客户咨询标准版报价、交付周期及批量采购折扣。")

    rag_snippets: list[str] = []
    for item in (rag_out.get("items") or [])[:3]:
        if isinstance(item, dict):
            snippet = str(item.get("snippet") or item.get("content") or item.get("title") or "").strip()
            if snippet:
                rag_snippets.append(snippet[:160])

    price_hint = "标准版 1,280 元/席/年；30 席适用 88 折，年费约 33,792 元；交付周期 5～10 个工作日；报价 30 日内有效。"
    if rag_snippets:
        price_hint = rag_snippets[0][:200]

    base_draft = str(email_out.get("draft") or "").strip()
    external_draft = base_draft or (
        f"尊敬的客户，您好：\n\n"
        f"感谢来信咨询。我们已理解您的诉求：{customer_need[:120]}\n\n"
        f"结合我方产品报价与交付政策，说明如下：\n"
        f"1. {price_hint}\n"
        f"2. 正式商务条款以合同及商务确认为准；如需对公账户与发票信息，我们将安排商务同事跟进。\n"
        f"3. 若您确认席位数与开通时间，我们可在合同签署后按标准流程开通租户。\n\n"
        f"此致\n敬礼"
    )

    excel_facts = ""
    rows = cols = None
    if excel_out.get("status") == "success":
        out = excel_out.get("output") or {}
        facts = out.get("facts") if isinstance(out.get("facts"), dict) else {}
        rows = facts.get("row_count") or out.get("row_count")
        cols = facts.get("col_count") or out.get("col_count")
        sections = out.get("sections") if isinstance(out.get("sections"), list) else []
        if sections:
            excel_facts = "；".join(str(s) for s in sections[:3])
        elif out.get("report"):
            excel_facts = str(out.get("report"))[:180]

    risks: list[str] = []
    if excel_out.get("mock") or excel_out.get("status") != "success":
        risks.append("销售表格未真实核对（未提供 file_id 或 Excel 调用失败），对外承诺的库存/区域交付能力缺少数据支撑。")
    else:
        risks.append(
            f"已对照销售表（{rows or '?'} 行 × {cols or '?'} 列）核对："
            + (excel_facts or "部分区域/产品线存在波动")
            + "，建议在对外回复中避免承诺具体到货日期，改为「以商务排期为准」。"
        )

    if rag_out.get("status") != "success" or int(rag_out.get("hit_count") or 0) < 1:
        risks.append("知识库未命中有效报价/交付条款，对外报价口径存在合规风险，需人工复核后再发送。")
    else:
        risks.append(
            f"RAG 已命中 {rag_out.get('hit_count')} 条条款，但邮件中的折扣/交付承诺仍需与最新价目表及商务政策二次对齐。"
        )

    if email_out.get("status") != "success":
        risks.append("未能解析真实询价邮件（请传入 email_id 或先在收件箱导入询价邮件），当前对外草稿基于任务描述生成。")
    else:
        risks.append(
            f"客户邮件主题「{subject[:28]}」若含加急交付或超量折扣诉求，需升级商务审批，不宜由一线直接承诺。"
        )

    while len(risks) < 3:
        risks.append("请销售负责人在发送前完成人工复核与留痕。")
    risks = risks[:3]

    brief = (
        f"已完成询价综合协同：邮件理解 + 知识库条款检索 + 销售表核对。"
        f" RAG 命中 {rag_out.get('hit_count', 0)} 条；"
        f" Excel {'已真实分析' if excel_out.get('status') == 'success' else '未真实分析'}。"
    )

    summary_text = (
        f"{brief}\n\n"
        "【可对外回复草稿】\n"
        f"{external_draft}\n\n"
        "【内部风险提示】\n"
        + "\n".join(f"{i + 1}. {r}" for i, r in enumerate(risks))
    )

    return {
        "brief": brief,
        "external_draft": external_draft,
        "internal_risks": risks,
        "summary_text": summary_text,
    }


def _agent_view_link(agent_id: str, *, task: str = "", file_id: str | None = None) -> dict[str, str]:
    """各 Agent 产物在功能板块的查看路径（前端路由）。"""
    rag_q = quote(_rag_search_query(task))
    links: dict[str, tuple[str, str]] = {
        "email_agent": ("/email?from=multi-agent", "去邮件 Agent"),
        "rag_agent": (f"/rag?from=multi-agent&tab=search&q={rag_q}", "去知识库检索"),
        "excel_agent": (
            f"/excel?from=multi-agent&file_id={quote(file_id or '')}",
            "去 Excel Agent",
        ),
        "ppt_agent": ("/ppt?from=multi-agent", "去 PPT Agent"),
        "calendar_agent": ("/calendar?from=multi-agent", "去日程管理"),
        "attendance_agent": ("/attendance?from=multi-agent", "去考勤中心"),
        "browser_agent": ("/browser-agent?from=multi-agent", "去浏览器 Agent"),
    }
    path, label = links.get(agent_id, ("", ""))
    return {"view_path": path, "view_label": label}


def _build_expected_outputs(
    selected: list[dict[str, str]],
    *,
    excel_result: dict[str, Any] | None = None,
    ppt_result: dict[str, Any] | None = None,
    email_result: dict[str, Any] | None = None,
    rag_result: dict[str, Any] | None = None,
    file_id: str | None = None,
    task: str = "",
) -> list[dict[str, Any]]:
    """最终产物列表：真实调用时返回可下载/可跳转信息。"""
    excel_result = excel_result or {}
    ppt_result = ppt_result or {}
    email_result = email_result or {}
    rag_result = rag_result or {}
    selected_ids = {agent["id"] for agent in selected}
    items: list[dict[str, Any]] = []

    if "excel_agent" in selected_ids:
        if excel_result.get("status") == "success":
            out = excel_result.get("output") or {}
            facts = out.get("facts") or {}
            rows = facts.get("row_count") or out.get("row_count")
            cols = facts.get("col_count") or out.get("col_count")
            items.append(
                {
                    "id": "out_excel_agent",
                    "name": f"Excel 洞察（file_id={file_id or excel_result.get('file_id', '')}）",
                    "kind": "xlsx",
                    "meta": f"{rows or '?'} 行 × {cols or '?'} 列 · 已生成分析摘要",
                    "status": "ready",
                    "agent_id": "excel_agent",
                    **(_agent_view_link("excel_agent", task=task, file_id=file_id or excel_result.get("file_id"))),
                }
            )
        else:
            items.append(
                {
                    "id": "out_excel_agent",
                    "name": "Excel 统计（mock）",
                    "kind": "xlsx",
                    "meta": "未提供 file_id 或调用失败",
                    "status": "waiting",
                    "agent_id": "excel_agent",
                }
            )

    if "ppt_agent" in selected_ids:
        if ppt_result.get("status") == "success":
            filename = str(ppt_result.get("filename") or "generated.pptx")
            download = str(ppt_result.get("download_url") or "")
            items.append(
                {
                    "id": "out_ppt_agent",
                    "name": filename,
                    "kind": "pptx",
                    "meta": "PPTX · 已生成，也可在 PPT Agent 页预览",
                    "status": "ready",
                    "agent_id": "ppt_agent",
                    "download_url": download,
                    **(_agent_view_link("ppt_agent", task=task)),
                }
            )
        else:
            items.append(
                {
                    "id": "out_ppt_agent",
                    "name": "销售汇报.pptx",
                    "kind": "pptx",
                    "meta": "PPT 未生成（需先成功调用 Excel 或检查配置）",
                    "status": "waiting",
                    "agent_id": "ppt_agent",
                }
            )

    for agent in selected:
        if agent["id"] in ("excel_agent", "ppt_agent", "email_agent", "rag_agent"):
            continue
        kind_map = {
            "email_agent": "email",
            "calendar_agent": "calendar",
            "attendance_agent": "attendance",
            "rag_agent": "doc",
            "browser_agent": "doc",
        }
        items.append(
            {
                "id": f"out_{agent['id']}",
                "name": _agent_output(agent["id"]) or agent["name"],
                "kind": kind_map.get(agent["id"], "doc"),
                "meta": "协同已完成 · 请在功能页查看真实结果",
                "status": "ready",
                "agent_id": agent["id"],
                **(_agent_view_link(agent["id"], task=task, file_id=file_id)),
            }
        )

    if "email_agent" in selected_ids:
        if email_result.get("status") == "success":
            subj = str(email_result.get("subject") or "邮件回复草稿")
            items.append(
                {
                    "id": "out_email_agent",
                    "name": subj,
                    "kind": "email",
                    "meta": "已真实调用邮件 extract + reply",
                    "status": "ready",
                    "agent_id": "email_agent",
                    **(_agent_view_link("email_agent", task=task)),
                }
            )
        else:
            items.append(
                {
                    "id": "out_email_agent",
                    "name": "邮件回复（mock）",
                    "kind": "email",
                    "meta": "无可用邮件或未传 email_id",
                    "status": "waiting",
                    "agent_id": "email_agent",
                }
            )

    if "rag_agent" in selected_ids:
        if rag_result.get("status") == "success":
            hits = rag_result.get("hit_count", 0)
            items.append(
                {
                    "id": "out_rag_agent",
                    "name": f"知识库检索（{hits} 条）",
                    "kind": "doc",
                    "meta": f"问题：{rag_result.get('question', '')[:40]}",
                    "status": "ready",
                    "agent_id": "rag_agent",
                    **(_agent_view_link("rag_agent", task=task)),
                }
            )
        else:
            items.append(
                {
                    "id": "out_rag_agent",
                    "name": "知识库检索（mock）",
                    "kind": "doc",
                    "meta": "RAG 调用失败或未配置知识库",
                    "status": "waiting",
                    "agent_id": "rag_agent",
                }
            )

    if not items:
        items.append(
            {
                "id": "out_summary",
                "name": "协同汇总结果.txt",
                "kind": "doc",
                "meta": "TXT · 8KB",
                "status": "ready",
                "agent_id": "orchestrator",
            }
        )
    return items


def _compose_collaboration_draft_body(
    *,
    inquiry_synthesis: dict[str, Any] | None,
    email_result: dict[str, Any] | None,
    summary: str,
) -> str:
    """拼装写入草稿箱的正文：优先询价综合稿，其次邮件 reply，最后汇总。"""
    inquiry = inquiry_synthesis or {}
    email_out = email_result or {}

    external = str(inquiry.get("external_draft") or "").strip()
    if external:
        risks = inquiry.get("internal_risks")
        if isinstance(risks, list) and risks:
            external += "\n\n---\n【内部风险提示】（供内部参考，请勿直接对外发送）\n"
            external += "\n".join(f"{i + 1}. {r}" for i, r in enumerate(risks[:3]))
        return external

    draft = str(email_out.get("draft") or "").strip()
    if draft:
        return draft

    return str(summary or "").strip()


def _resolve_reply_envelope(
    *,
    owner_id: str,
    source_email_id: int | None,
    email_result: dict[str, Any] | None,
) -> dict[str, str]:
    """根据源邮件解析回复草稿的主题与收发件人。"""
    default = {
        "subject": "多 Agent 协同回复草稿",
        "sender": "workflow@aiagent.com",
        "recipients": "unknown@example.com",
        "mailbox": "",
    }
    eid = source_email_id
    if eid is None and email_result:
        try:
            eid = int(email_result.get("email_id"))
        except (TypeError, ValueError):
            eid = None

    if eid is None:
        return default

    try:
        detail = email_client.get_email(int(eid), owner_id=owner_id)
        subject = str(detail.get("subject") or (email_result or {}).get("subject") or default["subject"])
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"
        return {
            "subject": subject,
            "sender": str(detail.get("recipients") or default["sender"]),
            "recipients": str(detail.get("sender") or default["recipients"]),
            "mailbox": str(detail.get("mailbox") or "").strip(),
        }
    except Exception:  # noqa: BLE001
        subj = str((email_result or {}).get("subject") or default["subject"])
        if not subj.lower().startswith("re:"):
            subj = f"Re: {subj}"
        return {**default, "subject": subj}


def _persist_collaboration_draft(
    *,
    task_id: str,
    owner_id: str,
    inquiry_synthesis: dict[str, Any] | None,
    email_result: dict[str, Any] | None,
    summary: str,
    source_email_id: int | None,
    logs: list[dict[str, Any]],
) -> int | None:
    """协同完成后将回复草稿写入邮件草稿箱。"""
    owner_id = (owner_id or "").strip()
    if not owner_id:
        return None

    body = _compose_collaboration_draft_body(
        inquiry_synthesis=inquiry_synthesis,
        email_result=email_result,
        summary=summary,
    )
    if not body.strip():
        return None

    envelope = _resolve_reply_envelope(
        owner_id=owner_id,
        source_email_id=source_email_id,
        email_result=email_result,
    )
    try:
        created = email_client.create_multi_agent_review_draft(
            subject=envelope["subject"],
            sender=envelope["sender"],
            recipients=envelope["recipients"],
            body=body,
            task_id=task_id,
            source_email_id=source_email_id,
            mailbox=envelope.get("mailbox") or None,
            owner_id=owner_id,
        )
        draft_id = int(created["id"])
        logs.append(
            {
                "time": _now(),
                "level": "success",
                "message": f"已将协同回复草稿写入邮件草稿箱 id={draft_id}（可到邮件模块草稿箱查看）",
            }
        )
        return draft_id
    except Exception as exc:  # noqa: BLE001
        logger.warning("persist multi-agent draft failed: %s", exc)
        logs.append(
            {
                "time": _now(),
                "level": "warning",
                "message": f"写入邮件草稿箱失败：{exc}",
            }
        )
        return None


def _apply_draft_view_links(expected: list[dict[str, Any]], draft_email_id: int | None) -> None:
    if not draft_email_id:
        return
    path = f"/email?folder=drafts&id={draft_email_id}&from=multi-agent"
    for item in expected:
        if item.get("id") in ("out_external_draft", "out_email_agent"):
            item["view_path"] = path
            item["view_label"] = "去草稿箱查看"
            item["meta"] = f"已写入邮件草稿箱 id={draft_email_id}"


def _append_inquiry_outputs(
    items: list[dict[str, Any]],
    inquiry: dict[str, Any] | None,
    *,
    task: str,
) -> list[dict[str, Any]]:
    if not inquiry or not inquiry.get("external_draft"):
        return items
    items.append(
        {
            "id": "out_external_draft",
            "name": "可对外回复草稿",
            "kind": "email",
            "meta": "邮件 Agent + RAG 条款综合生成",
            "status": "ready",
            "agent_id": "email_agent",
            **(_agent_view_link("email_agent", task=task)),
        }
    )
    risks = inquiry.get("internal_risks") if isinstance(inquiry.get("internal_risks"), list) else []
    items.append(
        {
            "id": "out_internal_risks",
            "name": "内部风险提示（3 条）",
            "kind": "doc",
            "meta": "；".join(str(r)[:36] for r in risks[:3]) or "见执行日志汇总",
            "status": "ready",
            "agent_id": "orchestrator",
        }
    )
    return items


def run_multi_agent_task(
    task: str,
    *,
    owner_id: str | None = None,
    file_id: str | None = None,
    email_id: int | None = None,
) -> dict[str, Any]:
    graph = build_orchestrator()
    final = graph.invoke(
        {
            "task": task,
            "plan": [],
            "selected_agents": [],
            "step_logs": [],
            "result": "",
            "owner_id": owner_id or "",
            "file_id": file_id or "",
            "email_id": email_id,
            "excel_result": {},
            "ppt_result": {},
            "email_result": {},
            "rag_result": {},
            "planner_source": "rules",
            "inquiry_synthesis": {},
        }
    )
    task_id = f"task_{uuid4().hex[:10]}"
    selected = final.get("selected_agents") or []
    logs = list(final.get("step_logs") or [])
    excel_result = final.get("excel_result") or {}
    ppt_result = final.get("ppt_result") or {}
    email_result = final.get("email_result") or {}
    rag_result = final.get("rag_result") or {}
    inquiry_synthesis = final.get("inquiry_synthesis") or {}
    summary = str(final.get("result") or "")
    planner_source = str(final.get("planner_source") or "rules")
    resolved_email_id = email_id
    if resolved_email_id is None and email_result.get("email_id") is not None:
        try:
            resolved_email_id = int(email_result["email_id"])
        except (TypeError, ValueError):
            resolved_email_id = None

    draft_email_id = _persist_collaboration_draft(
        task_id=task_id,
        owner_id=owner_id or "",
        inquiry_synthesis=inquiry_synthesis,
        email_result=email_result,
        summary=summary,
        source_email_id=resolved_email_id,
        logs=logs,
    )

    expected = _build_expected_outputs(
        selected,
        excel_result=excel_result,
        ppt_result=ppt_result,
        email_result=email_result,
        rag_result=rag_result,
        file_id=file_id,
        task=task,
    )
    expected = _append_inquiry_outputs(expected, inquiry_synthesis, task=task)
    _apply_draft_view_links(expected, draft_email_id)
    artifacts = [
        {"name": item["name"], "url": item.get("download_url") or ""}
        for item in expected
        if item.get("status") == "ready" and item.get("download_url")
    ]
    return {
        "task_id": task_id,
        "agent": "multi_agent_orchestrator",
        "status": "success",
        "output": {
            "task": task,
            "plan": final.get("plan") or [],
            "selected_agents": selected,
            "logs": logs,
            "timeline": _build_timeline(task=task, selected=selected, logs=logs),
            "topology": _build_topology(
                selected=selected,
                excel_result=excel_result,
                ppt_result=ppt_result,
                email_result=email_result,
                rag_result=rag_result,
            ),
            "expected_outputs": expected,
            "summary": summary,
            "planner_source": planner_source,
            "file_id": file_id,
            "email_id": resolved_email_id,
            "draft_email_id": draft_email_id,
            "inquiry_synthesis": inquiry_synthesis,
            "email_result": email_result,
            "rag_result": rag_result,
            "excel_result": excel_result,
            "ppt_download_url": ppt_result.get("download_url"),
            "ppt_filename": ppt_result.get("filename"),
        },
        "artifacts": artifacts,
        "next_action": ppt_result.get("download_url"),
    }
