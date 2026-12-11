# -*- coding: utf-8 -*-
"""生成美化版汇报 PPT v8：统一主题 + 章节页 + 流程图 caption + 问题对策表。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from docx_to_pptx import (
    DIAGRAMS,
    EXTRACT,
    FLOWCHART_IMAGES,
    FLOWCHART_OVERRIDES,
    LANGGRAPH_EXTRA_SLIDES,
    TEXT_FROM_IMAGES,
    group_text_sections,
)
from ppt_theme import (
    C_ACCENT,
    C_AGENT,
    C_BG,
    C_BORDER,
    C_PRIMARY,
    C_PRIMARY_MID,
    C_TEXT,
    C_TEXT_MUTED,
    C_WHITE,
    C_WORKFLOW,
    FONT,
    MARGIN_L,
    SLIDE_W,
    add_content_slide,
    add_cover_slide,
    add_diagram_slide,
    add_code_slide,
    add_footer,
    add_section_slide,
    add_table_slide,
    add_top_accent_bar,
    apply_base_background,
    set_no_line,
    set_shape_fill,
    style_paragraph,
)
from pptx.enum.shapes import MSO_SHAPE

DOCS = Path(__file__).resolve().parent
OUT_DOCS = DOCS / "文字文稿1_汇报_v12.pptx"
OUT_DESKTOP = Path.home() / "Desktop" / "文字文稿1_汇报_v12.pptx"

DIAGRAM_CAPTIONS = {
    "image4.png": "Superstep 超步：Plan → Execute → Update → Checkpoint",
    "image9.png": "多 Agent 执行链：planner 选 Agent → 并行 worker → 汇总",
    "image10.png": "主管-工人模式：Supervisor 拆任务、Worker 执行、结果回传",
}

PROBLEMS_TITLE = "工作流与多 Agent：真实业务中的问题与对策"
PROBLEMS_ROWS: list[tuple[str, str, str]] = [
    ("共性", "幻觉 / 编造报价与交付承诺", "RAG 阈值；来源引用；内外草稿分离；人工审核"),
    ("共性", "成本高、响应慢、Token 浪费", "分层模型；缓存；规则短路；异步队列"),
    ("共性", "LLM 超时、429、服务不可用", "退避重试；规则兜底；失败暂停不静默发送"),
    ("工作流", "输入不齐 → 节点 mock", "启动校验；缺参告警；context 只读传递"),
    ("工作流", "长流程中断、审核丢状态", "human_review 落盘 + Checkpoint；run_id 日志"),
    ("工作流", "AI 草稿未经审核外发", "强制人工审核；展示 RAG/表格摘要；审计留痕"),
    ("多 Agent", "planner 选错 / 漏选", "LLM+规则双轨；任务模板；返回 reason"),
    ("多 Agent", "缺 file_id/email_id 仍像完成", "前置校验；real/mock 区分；synthesis + 风险 3 条"),
]

SlideSpec = dict[str, Any]

INQUIRY_FLOW_CHART = DOCS / "diagrams" / "flowchart_inquiry_langgraph.png"
WORKFLOW_EMAIL_CHART = DOCS / "diagrams" / "flowchart_workflow_email_langgraph.png"

STAGE2_API_ROWS: list[tuple[str, str, str]] = [
    ("email_agent", "_call_email", "POST /email/{id}/extract + /reply"),
    ("rag_agent", "_call_rag", "POST /rag/search（询价 scope=pricing）"),
    ("excel_agent", "_call_excel", "POST /excel/agent action=insight"),
]

# ── 多 Agent 核心代码片段 ──
MA_CODE_BUILD = """def build_orchestrator():
    graph = StateGraph(OrchestratorState)
    graph.add_node("planner", planner)
    graph.add_node("executor", executor)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", END)
    return graph.compile()"""

MA_CODE_PLANNER = """def planner(state: OrchestratorState) -> dict[str, Any]:
    task = state["task"]
    selected = _pick_agents_llm(task)       # 优先 LLM
    if not selected:
        selected = _pick_agents(task)       # 关键词规则兜底
    return {
        "plan": plan,
        "selected_agents": selected,        # → executor 读取
        "step_logs": logs,
        "planner_source": planner_source,
    }"""

MA_CODE_EXECUTOR = """def executor(state: OrchestratorState) -> dict[str, Any]:
    selected = state.get("selected_agents") or []
    for agent in selected:
        if agent_id == "email_agent":
            email_out = _call_email(state, agent, logs)
        elif agent_id == "rag_agent":
            rag_out = _call_rag(state, agent, logs)
        elif agent_id == "excel_agent":
            excel_out = _call_excel(state, agent, logs)
    if _is_inquiry_combo_task(task):
        inquiry_pack = _synthesize_inquiry_response(
            email_out=email_out, rag_out=rag_out, excel_out=excel_out)
    return {
        "email_result": email_out or {},
        "rag_result": rag_out or {},
        "inquiry_synthesis": inquiry_pack or {},
        "result": summary,
    }"""

MA_CODE_SYNTHESIS = """if _is_inquiry_combo_task(task):
    inquiry_pack = _synthesize_inquiry_response(
        task=task,
        email_out=email_out,   # 客户诉求 + 初稿
        rag_out=rag_out,       # 报价/交付条款
        excel_out=excel_out,   # 销售表核对
    )
# → external_draft 对外草稿
# → internal_risks 内部风险 3 条
_persist_collaboration_draft(...)  # 草稿箱 [多Agent草稿]"""

# ── 工作流核心代码片段 ──
WF_CODE_BUILD = """class WorkflowRunState(TypedDict):
    logs: Annotated[list, operator.add]       # 日志追加
    context: Annotated[dict, _merge_dict]     # context 合并传参
    branch: str                               # 条件边：通过/驳回
    status: str                               # waiting_human / running

graph = StateGraph(WorkflowRunState)
for nid, node in node_map.items():
    graph.add_node(nid, lambda s: _run_step(node, s))
graph.add_edge(START, entry)
compiled = graph.compile()
final = compiled.invoke(initial)"""

WF_CODE_EXTRACT = """elif ntype == "email_recognize":
    email_id = _resolve_email_id(state, config)  # 读 context
    result = email_client.extract_email(email_id, ...)
    ctx["email_id"] = email_id
    ctx["email"] = { "id", "subject", "sender", ... }
    return { "logs": logs, "context": ctx, ... }"""

WF_CODE_AI = """elif ntype == "ai_generate":
    rag_items = state_ctx.get("rag_items") or []
    detail = email_client.get_email(email_id, ...)
    draft, mode = _compose_workflow_reply(
        subject=subject, sender=sender, body=body,
        rag_items=rag_items, tone=tone)      # LLM + RAG
    ctx["draft"] = draft
    return { "logs": logs, "context": ctx, ... }"""

WF_CODE_REVIEW = """# human_review 首次到达 → 暂停
ctx["pending_review"] = { "draft", "email_id", ... }
return { "context": ctx, "status": "waiting_human" }

# LangGraph 条件边
def _router(state):
    if human and state.get("status") == "waiting_human":
        return "__wait__"    # → END 暂停
    return state.get("branch") or "通过"  # approve → 发送"""

WF_CODE_CONTEXT = """# context 传递链（智能邮件）
trigger          → ctx["email_id"], ctx["email"]
email_recognize  → ctx["extract"]
rag_search       → ctx["rag_items"], ctx["rag_hits"]
ai_generate      → ctx["draft"]
human_review     → ctx["pending_review"], status=waiting_human
auto_send        → 读 ctx["draft"] 外发/归档"""


def _code(title: str, code: str, filepath: str, accent) -> SlideSpec:
    return {"kind": "code", "title": title, "code": code, "filepath": filepath, "accent": accent}


def _workflow_email_implementation_slides() -> list[SlideSpec]:
    """智能邮件处理工作流：阶段 1～6 × LangGraph。"""
    return [
        {
            "kind": "section",
            "title": "智能邮件处理工作流",
            "subtitle": "画布 SOP × LangGraph · workflow_runner.py",
            "accent": C_WORKFLOW,
        },
        {
            "kind": "content",
            "title": "LangGraph 动态图 + 任务入口",
            "accent": C_WORKFLOW,
            "bullets": [
                "模板 SOP：触发 → 邮件识别 → RAG 检索 → AI 生成 → 人工审核 → 发送/归档",
                "与多 Agent 不同：画布 nodes/edges 编译成 LangGraph，非固定两节点",
                "代码：build_and_run_workflow() — 每个画布节点 = 一个 LangGraph Node",
                "State：WorkflowRunState — context / logs / branch / status",
                "context 像白板：email_id、extract、rag_items、draft、pending_review",
                "入口：POST /api/v1/workflow/{id}/run 或 trigger-from-email",
            ],
        },
        _code(
            "核心代码：WorkflowRunState + 动态编译",
            WF_CODE_BUILD,
            "backend/app/agents/orchestrator/workflow_runner.py · build_and_run_workflow",
            C_WORKFLOW,
        ),
        _code(
            "核心代码：context 传递链",
            WF_CODE_CONTEXT,
            "workflow_runner.py · _run_step 各节点读写 context",
            C_WORKFLOW,
        ),
        {
            "kind": "content",
            "title": "阶段 1：trigger 触发 — 绑定邮件",
            "accent": C_WORKFLOW,
            "bullets": [
                "节点类型：trigger · 流程起点",
                "LangGraph：START → 触发器节点 → 下一节点",
                "业务：确定本轮处理哪封邮件，写入 context.email_id / context.email",
                "未指定 email_id 时：从收件箱 list_inbox_emails 自动取第一封",
                "同时记录 account_email、triggered=true",
                "缺邮件时打 warning，后续节点可能降级 mock",
            ],
        },
        {
            "kind": "content",
            "title": "阶段 2：email_recognize 邮件识别",
            "accent": C_WORKFLOW,
            "bullets": [
                "节点类型：email_recognize",
                "真实调用：POST /email/{id}/extract（email_client.extract_email）",
                "从 context 读取 email_id，解析客户诉求、主题、附件等",
                "结果 merge 进 context.email、context.extract",
                "注意：工作流走 extract，不走多 Agent 编排器",
                "失败时可 skip_on_failure 继续，或 status=failed 终止",
            ],
        },
        _code(
            "核心代码：email_recognize（阶段 2）",
            WF_CODE_EXTRACT,
            "workflow_runner.py · _run_step · ntype == email_recognize",
            C_WORKFLOW,
        ),
        {
            "kind": "content",
            "title": "阶段 3：rag_search 知识库检索",
            "accent": C_WORKFLOW,
            "bullets": [
                "节点类型：rag_search（可选 rag_optimize 优化排序）",
                "真实调用：POST /rag/search",
                "节点配置：kb_scope、top_k、score_threshold、search_mode",
                "写入 context：rag_items、rag_hits、rag_question、rag_knowledge_base_id",
                "RAG 未命中默认不阻断（strict=false），流程仍可继续 AI 生成",
                "为 ai_generate 提供可引用的制度/报价/FAQ 片段",
            ],
        },
        {
            "kind": "content",
            "title": "阶段 4：ai_generate AI 生成回复",
            "accent": C_WORKFLOW,
            "bullets": [
                "节点类型：ai_generate",
                "读取：原信 subject/body + context.rag_items",
                "生成逻辑：_compose_workflow_reply() — 优先 LLM+RAG，失败启发式+RAG",
                "设计取舍：工作流引擎直接调 LLM，不走 email_agent.reply（路径稳定）",
                "写入 context.draft、context.reply_mode",
                "上游无 RAG 时会对主题/正文再检索一次兜底",
            ],
        },
        _code(
            "核心代码：ai_generate（阶段 4）",
            WF_CODE_AI,
            "workflow_runner.py · _compose_workflow_reply",
            C_WORKFLOW,
        ),
        {
            "kind": "content",
            "title": "阶段 5：human_review 人工审核（Human-in-the-loop）",
            "accent": C_WORKFLOW,
            "bullets": [
                "节点类型：human_review · LangGraph 条件边核心",
                "首次到达：status=waiting_human → 条件边路由 END，图执行暂停",
                "pending_review 写入 context；草稿 create_review_draft 进邮件草稿箱",
                "待审核落库 + workflow_pending_runs.json（防进程重启丢状态）",
                "用户 POST /workflow/{id}/resume（approve/reject）→ resume_workflow_review",
                "恢复后从 human_review 节点 re-invoke，条件边走「通过」或「驳回」",
            ],
        },
        _code(
            "核心代码：human_review 暂停 + 条件边（阶段 5）",
            WF_CODE_REVIEW,
            "workflow_runner.py · _run_step + add_conditional_edges",
            C_WORKFLOW,
        ),
        {
            "kind": "content",
            "title": "阶段 6：auto_send / 归档",
            "accent": C_WORKFLOW,
            "bullets": [
                "通过分支：auto_send — create_sent_draft 或发送留痕",
                "驳回分支：归档 / 结束 — archive_email 或流程终止",
                "分支由 human_review 的 branch（通过/驳回）+ 条件边决定",
                "读取 context.draft（含人工修改后的 __review_draft）",
                "全流程 logs 追加到 State.logs，供前端执行动画与历史查询",
                "核心价值：对外发送前必经人工闸门，合规可审计",
            ],
        },
        {
            "kind": "diagram",
            "path": WORKFLOW_EMAIL_CHART,
            "caption": "六阶段：trigger → 识别 → RAG → AI → 审核 → 发送/归档",
            "accent": C_WORKFLOW,
        },
    ]


def _append_workflow_email_slides(plan: list[SlideSpec]) -> None:
    """在「复杂任务实现 / 生产落地」之前插入工作流邮件六阶段。"""
    markers = ("复杂任务实现", "生产落地")
    insert_at = next(
        (i for i, s in enumerate(plan) if s.get("kind") == "section" and s.get("title") in markers),
        len(plan),
    )
    for offset, spec in enumerate(_workflow_email_implementation_slides()):
        plan.insert(insert_at + offset, spec)


def _inquiry_implementation_slides() -> list[SlideSpec]:
    """多 Agent 复杂任务：阶段 1～3 × LangGraph。"""
    return [
        {
            "kind": "section",
            "title": "复杂任务实现",
            "subtitle": "询价综合 × LangGraph · graph.py",
            "accent": C_AGENT,
        },
        {
            "kind": "content",
            "title": "LangGraph 骨架 + 任务入口",
            "accent": C_ACCENT,
            "bullets": [
                "复杂任务：理解询价邮件 → 检索报价 → 对照销售表 → 对外草稿 + 内部风险 3 条",
                "LangGraph 图：START → planner（Node）→ executor（Node）→ END",
                "代码：build_orchestrator() · StateGraph(OrchestratorState)",
                "State 传递：task、email_id、file_id、selected_agents、各模块 result",
                "入口：POST /api/v1/agents/run → run_multi_agent_task() → graph.invoke()",
            ],
        },
        _code(
            "核心代码：build_orchestrator（LangGraph 两节点）",
            MA_CODE_BUILD,
            "backend/app/agents/orchestrator/graph.py",
            C_ACCENT,
        ),
        {
            "kind": "content",
            "title": "阶段 1：planner 节点 — Plan（规划）",
            "accent": C_AGENT,
            "bullets": [
                "LangGraph 行为：读 State 里的 task，return 增量更新写入 State",
                "业务逻辑：根据任务语义决定「本轮用哪些 Agent」",
                "优先 _pick_agents_llm(task) — LLM 返回 JSON 列表 agents",
                "失败则 _pick_agents(task) — 关键词规则兜底（邮件/报价/表格等）",
                "询价任务示例：同时命中邮件 + 报价检索 + 销售表 → email + RAG + Excel",
                "输出字段：selected_agents、plan、planner_source、step_logs",
                "对应 Superstep 的 Plan 阶段 — 选出本轮执行节点",
            ],
        },
        _code(
            "核心代码：planner 规划器（阶段 1）",
            MA_CODE_PLANNER,
            "graph.py · planner · _pick_agents_llm / _pick_agents",
            C_AGENT,
        ),
        {
            "kind": "table",
            "title": "阶段 2：executor 节点 — Execute（执行）",
            "headers": ("Agent", "代码函数", "真实调用接口"),
            "rows": STAGE2_API_ROWS,
            "accent": C_AGENT,
            "col_widths": [Inches(2.0), Inches(2.8), Inches(7.5)],
        },
        _code(
            "核心代码：executor 执行器（阶段 2）",
            MA_CODE_EXECUTOR,
            "graph.py · executor · _call_email/_call_rag/_call_excel",
            C_AGENT,
        ),
        {
            "kind": "content",
            "title": "阶段 2 补充：Execute + Update",
            "accent": C_AGENT,
            "bullets": [
                "LangGraph 行为：读 selected_agents、email_id、file_id，执行后 return 结果字典",
                "executor 按 selected 列表串行调用 _call_email / _call_rag / _call_excel",
                "各 Worker 通过 HTTP Client 调真实服务，不是 LangGraph 子节点",
                "写入 State：email_result、rag_result、excel_result、step_logs",
                "对应 Superstep 的 Execute + Update — 跑完再 merge 进全局 State",
                "缺 file_id / email_id 会降级 mock，日志与后续风险会明示",
            ],
        },
        {
            "kind": "content",
            "title": "阶段 3：synthesis 合成（仍在 executor 内）",
            "accent": C_AGENT,
            "bullets": [
                "识别：_is_inquiry_combo_task(task) — 同时含邮件 + 知识检索 + 表格核对语义",
                "合成：_synthesize_inquiry_response(email_out, rag_out, excel_out)",
                "三源输入 → 两类输出（不是简单拼接）：",
                "  · email_out → 客户诉求、主题、初稿",
                "  · rag_out → 报价/交付口径 → 对外草稿",
                "  · excel_out → 库存/业绩事实 → 内部风险判断",
                "动态生成内部风险 3 条（Excel 未核对 / RAG 未命中 / 邮件未解析 等）",
                "invoke 结束后：_persist_collaboration_draft → 草稿箱 [多Agent草稿]",
            ],
        },
        _code(
            "核心代码：synthesis 合成（阶段 3）",
            MA_CODE_SYNTHESIS,
            "graph.py · _synthesize_inquiry_response · _persist_collaboration_draft",
            C_AGENT,
        ),
        {
            "kind": "diagram",
            "path": INQUIRY_FLOW_CHART,
            "caption": "全链路：invoke → planner → executor → 三源 API → synthesis → 草稿箱",
            "accent": C_AGENT,
        },
    ]


def _append_inquiry_slides(plan: list[SlideSpec]) -> None:
    """在「生产落地」章节前插入复杂任务实现幻灯片。"""
    insert_at = next((i for i, s in enumerate(plan) if s.get("kind") == "section" and s.get("title") == "生产落地"), len(plan))
    for offset, spec in enumerate(_inquiry_implementation_slides()):
        plan.insert(insert_at + offset, spec)


def _plan_slides(blocks: list[dict]) -> list[SlideSpec]:
    plan: list[SlideSpec] = [{"kind": "cover"}]

    section_langgraph = False
    section_multi = False
    section_value = False

    for block in blocks:
        if block.get("kind") != "image" or not block.get("images"):
            continue
        img_name = block["images"][0]

        if img_name == "image2.png" and not section_langgraph:
            plan.append({"kind": "section", "title": "LangGraph 运行机制", "subtitle": "State · Node · Edge · Superstep", "accent": C_ACCENT})
            section_langgraph = True

        if img_name == "image7.png" and not section_multi:
            plan.append({"kind": "section", "title": "多 Agent 协同编排", "subtitle": "Planner · Executor · 模块真实调用", "accent": C_AGENT})
            section_multi = True

        if img_name in FLOWCHART_IMAGES:
            chart = FLOWCHART_OVERRIDES.get(img_name, EXTRACT / img_name)
            if chart.exists():
                plan.append(
                    {
                        "kind": "diagram",
                        "path": chart,
                        "caption": DIAGRAM_CAPTIONS.get(img_name, "架构流程图"),
                        "accent": C_ACCENT if "superstep" in chart.name.lower() else C_AGENT,
                    }
                )
        elif img_name in TEXT_FROM_IMAGES:
            title, bullets = TEXT_FROM_IMAGES[img_name]
            accent = C_WORKFLOW if img_name in {"image1.png", "image8.png", "image12.png", "image13.png"} else C_PRIMARY_MID
            if img_name in {"image7.png", "image11.png"}:
                accent = C_AGENT
            plan.append({"kind": "content", "title": title, "bullets": bullets, "accent": accent})
            if img_name == "image3.png":
                for et, eb in LANGGRAPH_EXTRA_SLIDES:
                    plan.append({"kind": "content", "title": et, "bullets": eb, "accent": C_ACCENT})

    for sec_title, sec_bullets in group_text_sections(blocks):
        if not section_value:
            plan.append({"kind": "section", "title": "多 Agent 业务价值", "subtitle": "职责拆分 · 复杂任务 · 合规协作", "accent": C_AGENT})
            section_value = True
        plan.append({"kind": "content", "title": sec_title, "bullets": sec_bullets, "accent": C_AGENT})

    _append_workflow_email_slides(plan)
    _append_inquiry_slides(plan)
    plan.append({"kind": "section", "title": "生产落地", "subtitle": "问题识别与治理对策", "accent": C_PRIMARY})
    plan.append({"kind": "problems"})
    plan.append({"kind": "closing"})
    return plan


def _set_cell(cell, text: str, *, bold: bool = False, size: int = 11, center: bool = False, color: RGBColor = C_TEXT):
    cell.text = ""
    p = cell.text_frame.paragraphs[0]
    p.text = text
    style_paragraph(p, size=size, bold=bold, color=color, align=PP_ALIGN.CENTER if center else PP_ALIGN.LEFT)
    cell.text_frame.word_wrap = True
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    cell.margin_left = Inches(0.07)
    cell.margin_right = Inches(0.07)
    cell.margin_top = Inches(0.05)
    cell.margin_bottom = Inches(0.05)


def _add_problems_slide(prs: Presentation, page: int, total: int) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    apply_base_background(slide)
    add_top_accent_bar(slide, C_PRIMARY)

    title_box = slide.shapes.add_textbox(MARGIN_L, Inches(0.32), SLIDE_W - MARGIN_L * 2, Inches(0.55))
    style_paragraph(title_box.text_frame.paragraphs[0], size=24, bold=True, color=C_PRIMARY)
    title_box.text_frame.paragraphs[0].text = PROBLEMS_TITLE

    sub = slide.shapes.add_textbox(MARGIN_L, Inches(0.82), SLIDE_W - MARGIN_L * 2, Inches(0.3))
    style_paragraph(sub.text_frame.paragraphs[0], size=12, color=C_TEXT_MUTED)
    sub.text_frame.paragraphs[0].text = "控不确定性 · 保合规 · 可观测 · 人机协同"

    n_rows = len(PROBLEMS_ROWS) + 1
    table = slide.shapes.add_table(n_rows, 3, MARGIN_L, Inches(1.18), SLIDE_W - MARGIN_L * 2, Inches(5.55)).table
    for j, w in enumerate([Inches(1.05), Inches(3.2), Inches(8.0)]):
        table.columns[j].width = w

    for j, h in enumerate(("维度", "典型问题", "细化对策")):
        _set_cell(table.cell(0, j), h, bold=True, size=12, center=(j == 0), color=C_WHITE)
        fill = table.cell(0, j).fill
        fill.solid()
        fill.fore_color.rgb = C_PRIMARY

    row_colors = {"共性": RGBColor(0xF0, 0xF4, 0xF8), "工作流": RGBColor(0xE6, 0xF4, 0xF8), "多 Agent": RGBColor(0xF2, 0xEA, 0xF8)}
    for i, (dim, prob, sol) in enumerate(PROBLEMS_ROWS, start=1):
        bg = row_colors.get(dim, C_BG)
        for j, txt, bold, sz, cen in [
            (0, dim, True, 11, True),
            (1, prob, False, 11, False),
            (2, sol, False, 10, False),
        ]:
            _set_cell(table.cell(i, j), txt, bold=bold, size=sz, center=cen)
            f = table.cell(i, j).fill
            f.solid()
            f.fore_color.rgb = bg

    foot = slide.shapes.add_textbox(MARGIN_L, Inches(6.82), SLIDE_W - MARGIN_L * 2, Inches(0.35))
    fp = foot.text_frame.paragraphs[0]
    fp.text = "口诀：工作流管流程与审核闸门 · 多 Agent 管任务拆解与模块协同 · 对外动作必须可追溯"
    style_paragraph(fp, size=11, color=C_TEXT_MUTED, align=PP_ALIGN.CENTER)
    fp.font.italic = True

    add_footer(slide, page, total)


def _add_closing_slide(prs: Presentation, page: int, total: int) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_W, Inches(7.5))
    set_shape_fill(bg, C_PRIMARY)
    set_no_line(bg)

    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5.8), Inches(2.5), Inches(1.8), Inches(0.08))
    set_shape_fill(stripe, C_ACCENT)
    set_no_line(stripe)

    tb = slide.shapes.add_textbox(Inches(2.5), Inches(2.75), Inches(8.3), Inches(1.2))
    tp = tb.text_frame.paragraphs[0]
    tp.text = "感谢聆听"
    style_paragraph(tp, size=44, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER)

    sb = slide.shapes.add_textbox(Inches(2.5), Inches(4.0), Inches(8.3), Inches(0.5))
    sp = sb.text_frame.paragraphs[0]
    sp.text = "工作流 × 多 Agent · 可控、可审、可落地的智能办公"
    style_paragraph(sp, size=16, color=RGBColor(0xCC, 0xE4, 0xF7), align=PP_ALIGN.CENTER)

    add_footer(slide, page, total, label="aioffice-system · 答辩汇报")


def build_presentation(blocks: list[dict]) -> Presentation:
    plan = _plan_slides(blocks)
    total = len(plan)
    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = Inches(7.5)

    for i, spec in enumerate(plan, start=1):
        kind = spec["kind"]
        if kind == "cover":
            add_cover_slide(prs)
        elif kind == "section":
            add_section_slide(
                prs,
                spec["title"],
                spec.get("subtitle", ""),
                accent=spec.get("accent", C_ACCENT),
                page=i,
                total=total,
            )
        elif kind == "content":
            add_content_slide(
                prs,
                spec["title"],
                spec["bullets"],
                page=i,
                total=total,
                accent=spec.get("accent", C_PRIMARY_MID),
            )
        elif kind == "diagram":
            add_diagram_slide(
                prs,
                spec["path"],
                spec["caption"],
                page=i,
                total=total,
                accent=spec.get("accent", C_ACCENT),
            )
        elif kind == "table":
            add_table_slide(
                prs,
                spec["title"],
                spec["headers"],
                spec["rows"],
                page=i,
                total=total,
                accent=spec.get("accent", C_PRIMARY_MID),
                col_widths=spec.get("col_widths"),
            )
        elif kind == "code":
            add_code_slide(
                prs,
                spec["title"],
                spec["code"],
                page=i,
                total=total,
                filepath=spec.get("filepath", ""),
                accent=spec.get("accent", C_PRIMARY_MID),
                font_size=spec.get("font_size", 13),
            )
        elif kind == "problems":
            _add_problems_slide(prs, i, total)
        elif kind == "closing":
            _add_closing_slide(prs, i, total)
    return prs


def main() -> None:
    from render_inquiry_langgraph_flow import render as render_inquiry
    from render_workflow_email_flow import render as render_workflow

    render_inquiry()
    render_workflow()
    blocks = json.loads((EXTRACT / "blocks.json").read_text(encoding="utf-8"))
    prs = build_presentation(blocks)
    for out in (OUT_DOCS, OUT_DESKTOP):
        prs.save(str(out))
        print(f"OK: {out} ({len(prs.slides)} slides)")


if __name__ == "__main__":
    main()
