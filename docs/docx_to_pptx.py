# -*- coding: utf-8 -*-
"""从 文字文稿1.docx 生成 PPT：文字转文字页，流程图原图全屏保留。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches, Pt

EXTRACT = Path(__file__).resolve().parent / "_docx_extract"
DIAGRAMS = Path(__file__).resolve().parent / "diagrams"
OUT_DOCS = Path(__file__).resolve().parent / "文字文稿1_汇报_v6.pptx"
OUT_DESKTOP = Path.home() / "Desktop" / "文字文稿1_汇报_v6.pptx"

# 流程图类：保留为图片（全屏嵌入）
FLOWCHART_IMAGES = {"image4.png", "image9.png", "image10.png", "image14.png"}

# 用户提供的流程图 → 覆盖 docx 原图路径（按 blocks 顺序插入）
FLOWCHART_OVERRIDES: dict[str, Path] = {
    "image4.png": DIAGRAMS / "flowchart_superstep.png",          # Superstep Plan/Execute/Update
    "image9.png": DIAGRAMS / "flowchart_planner_parallel.png",   # planner → 并行 worker
    "image10.png": DIAGRAMS / "flowchart_supervisor_worker.png", # 主管-工人模式
}

# 文字类图片：转为 PPT 文字页（按 docx 顺序）
TEXT_FROM_IMAGES: dict[str, tuple[str, list[str]]] = {
    "image1.png": (
        "工作流的业务意义",
        [
            "把大模型原始能力，包装成符合业务规则、可控、可运维、可复用的业务流程，",
            "让 AI 从 Demo 变成可以上线赚钱的产品。",
        ],
    ),
    "image2.png": (
        "LangGraph 是什么",
        [
            "LangGraph 是智能体运行框架。",
            "预先编排好整个图的骨架（节点、允许的跳转路径、循环回路）；",
            "每一步实际走向，由运行时状态 / 大模型动态决策，",
            "智能体在这个约束好的图里面自主运行。",
            "解决老 LangChain Chain 只能线性固定 SOP 的痛点。",
            "支持：循环、分支、并行、状态持久、人工介入。",
        ],
    ),
    "image3.png": (
        "LangGraph 核心三要素",
        [
            "① State 全局共享状态（白板/数据总线）",
            "   · 全图唯一共享数据容器，节点返回增量更新",
            "   · 含 query、消息、工具结果、中间变量；Reducer 定义字段合并",
            "   · 关键：节点不直接改 state，返回 {field: new_value}，框架统一 merge",
            "② Node 节点（执行单元）",
            "   · Python 函数：调 LLM、RAG、工具 API、业务校验",
            "   · 输入当前 State，输出增量更新字典",
            "③ Edge 边（控制流转）",
            "   · 普通边：A 完成固定跳 B",
            "   · 条件边：根据 State 动态决定下一跳，实现分支与循环",
        ],
    ),
    "image5.png": (
        "Top-K 召回数量",
        [
            "定义：向量库返回相似度最高的前 K 个文档块。",
            "例：top_k=3 → 只取分数最高的 3 块文档。",
            "作用：控制多少候选片段送入后续大模型。",
            "特点：",
            "  · 不管相似度高低，硬取前 K 条",
            "  · K 越大：信息多，但噪声多、token 消耗高",
            "  · K 越小：上下文干净，但易漏关键材料",
            "经验：业务常用 top_k=3~8；长文档库 5~10，小库 2~4。",
        ],
    ),
    "image6.png": (
        "相似度阈值（score threshold）",
        [
            "定义：设置分数门槛，低于该分数直接丢弃文档块。",
            "向量相似度一般 0~1，越靠近 1 越相似。",
            "举例 threshold=0.7：",
            "  · 相似度 ≥ 0.7 → 保留",
            "  · 相似度 < 0.7 → 过滤丢弃",
            "与 Top-K 区别：",
            "  · Top-K：控制数量，不管质量",
            "  · 阈值：控制质量门槛，合格才留下",
            "常组合使用：先 Top-K 候选，再阈值过滤低分块。",
        ],
    ),
    "image7.png": (
        "多 Agent：固定两节点图",
        [
            "build_orchestrator()：StateGraph → planner → executor → END",
            "流程：START → planner（选 Agent）→ executor（逐个调用）→ END",
            "planner：根据任务关键词或 LLM，决定用哪些 Agent（邮件/RAG/Excel 等）",
            "executor：按顺序真实调用各模块 API；询价场景 synthesis 并写草稿箱",
        ],
    ),
    "image8.png": (
        "工作流节点库（10 种流程节点）",
        [
            "节点库是 10 种流程节点，不是 Agent：",
            "触发器 · 条件分支 · 延时等待 · 邮件识别 · RAG 检索 · RAG 优化",
            "AI 生成 · 人工审核 · 自动发送 · 归档",
            "用户拖拽的是「邮件识别」「RAG 检索」等 SOP 步骤，",
            "不是 email_agent、rag_agent。",
        ],
    ),
    "image11.png": (
        "Planner 规划器 & Executor 执行器",
        [
            "Plan-and-Execute 模式",
            "通俗类比：项目经理（规划器）+ 开发工程师（执行器）",
            "规划器：只做方案拆解，不下手干活；输出任务清单、步骤计划",
            "执行器：只干活，接收任务，调用工具完成子任务，返回结果",
        ],
    ),
    "image12.png": (
        "工作流真实运行时的 Agent 参与",
        [
            "工作流真实运行时不会走多 Agent 编排器，画布上是固定节点流水线。",
            "邮件识别：调用邮件模块 email_agent 做 extract",
            "RAG 检索：调 RAG 服务 API",
            "AI 生成回复：工作流引擎在 workflow_runner 里直接调 LLM，",
            "不用 email_agent.reply。",
        ],
    ),
    "image13.png": (
        "工作流 vs 多 Agent：关系与混合使用",
        [
            "工作流是编排调度层：定义节点流转、状态管理；",
            "节点可以是普通函数也可以是 Agent；流程由代码控制，稳定性高。",
            "多 Agent 协同：多个独立角色与自主推理能力的智能体共同完成复杂任务；",
            "可借助工作流作调度载体，运行时动态分配子任务，但 token 成本更高。",
            "二者不互斥：生产环境常混合使用——",
            "工作流管控整体流转，Agent 承担各子任务的智能执行。",
        ],
    ),
}

# LangGraph 章节补充（插在「核心三要素」之后、Superstep 流程图之前）
LANGGRAPH_EXTRA_SLIDES: list[tuple[str, list[str]]] = [
    (
        "Checkpointer 检查点持久化（存档读档）",
        [
            "每一轮 Superstep 执行完，自动保存 State 快照。",
            "能力：",
            "  · 故障恢复：程序崩溃，从断点继续跑，不用从头执行",
            "  · Human-in-the-loop 人工介入：流程可暂停，等待人审批后再继续",
            "  · 会话记忆：同一个 thread_id 维持长对话上下文",
        ],
    ),
    (
        "Pregel + Superstep（超步）",
        [
            "Pregel：Google 的图计算 BSP（批量同步并行）模型；",
            "LangGraph 底层执行引擎基于 Pregel 实现。",
            "Superstep（超步）：Pregel 最小一轮执行周期；",
            "LangGraph 整图一轮一轮重复跑 Superstep，直到没有可执行节点即结束。",
            "BSP 核心：计算 → 全局屏障等待全部节点跑完 → 统一更新状态 → 进入下一轮；",
            "同一轮超步内，节点看不到彼此的修改。",
            "一轮 Superstep 三大阶段（必背）：",
            "  · Plan 规划阶段：挑选本轮哪些节点要跑",
            "  · Execute 执行阶段：选中节点并行运行",
            "  · Update 更新提交阶段：全部节点跑完，统一合并状态、打 Checkpoint 快照",
        ],
    ),
    (
        "LangGraph 底层 BSP 批量同步并行模型",
        [
            "LangGraph 底层基于 Pregel BSP 模型，以 Superstep 超步作为最小迭代单元。",
            "每轮超步分为三个阶段：",
            "  · Plan：规划筛选节点",
            "  · Execute：并行执行节点",
            "  · Update：全局屏障合并状态并持久化快照",
            "同一超步内节点只能读取上一轮的状态快照；",
            "节点输出先缓存，全部节点完成后才统一更新全局状态；",
            "本轮节点互相看不到彼此修改。",
            "一轮结束开启下一轮超步；没有活跃节点则流程终止。",
        ],
    ),
    (
        "多轮超步：何时开启新一轮？",
        [
            "多轮超步来源于：串行多个节点、条件分支、图内循环。",
            "核心约束：同一个超步看不到本轮内部产生的 update；",
            "  · 若后一节点需读取前一节点输出 → 必须开启新一轮超步",
            "Agent 循环调用场景：",
            "  · 每一轮「工具调用 → 决策」新增若干超步",
            "  · 每轮超步结束生成 checkpoint 快照，支持断点恢复",
            "答辩联系：工作流 human_review 暂停/恢复、多 Agent planner→executor 均依赖此机制",
        ],
    ),
]


def fill_picture(prs: Presentation, slide, img_path: Path):
    """铺满全屏（cover 模式，等比放大至覆盖整页）。"""
    pic = slide.shapes.add_picture(str(img_path), 0, 0)
    sw, sh = prs.slide_width, prs.slide_height
    ratio = max(sw / pic.width, sh / pic.height)
    pic.width = int(pic.width * ratio)
    pic.height = int(pic.height * ratio)
    pic.left = int((sw - pic.width) / 2)
    pic.top = int((sh - pic.height) / 2)


def add_text_slide(prs: Presentation, title: str, bullets: list[str]):
    if not bullets:
        layout = prs.slide_layouts[0]
        slide = prs.slides.add_slide(layout)
        if slide.shapes.title:
            slide.shapes.title.text = title
        return
    layout = prs.slide_layouts[1] if len(prs.slide_layouts) > 1 else prs.slide_layouts[0]
    slide = prs.slides.add_slide(layout)
    if slide.shapes.title:
        slide.shapes.title.text = title
    body = slide.placeholders[1] if len(slide.placeholders) > 1 else None
    if body is None:
        return
    tf = body.text_frame
    tf.clear()
    for i, line in enumerate(bullets):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line
        p.level = 1 if line.startswith("  ·") or line.startswith("  ·") else (
            1 if line.startswith("   ") else 0
        )
        if line.startswith("①") or line.startswith("②") or line.startswith("③"):
            p.level = 0
        p.font.size = Pt(17 if p.level == 0 else 15)


def group_text_sections(blocks: list[dict]) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    title, bullets = "", []

    def flush():
        nonlocal title, bullets
        if title or bullets:
            sections.append((title or "补充说明", bullets))
        title, bullets = "", []

    for block in blocks:
        if block.get("kind") != "text":
            continue
        text = (block.get("text") or "").strip()
        if not text:
            continue
        if text == "多 Agent 协同核心业务价值":
            flush()
            title = text
            continue
        if re.match(r"^\d+\.", text):
            flush()
            title = text
            continue
        bullets.append(text)
    flush()
    return sections


def main() -> None:
    blocks = json.loads((EXTRACT / "blocks.json").read_text(encoding="utf-8"))
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    cover = prs.slides.add_slide(prs.slide_layouts[0])
    if cover.shapes.title:
        cover.shapes.title.text = "工作流与多 Agent 协同"
    if len(cover.placeholders) > 1:
        cover.placeholders[1].text = "文字文稿1 · 文字转页 / 流程图全屏"

    for block in blocks:
        if block.get("kind") != "image" or not block.get("images"):
            continue
        img_name = block["images"][0]
        img_path = EXTRACT / img_name
        if img_name in FLOWCHART_IMAGES:
            chart_path = FLOWCHART_OVERRIDES.get(img_name, img_path)
            if chart_path.exists():
                slide = prs.slides.add_slide(blank)
                fill_picture(prs, slide, chart_path)
        elif img_name in TEXT_FROM_IMAGES:
            t, bullets = TEXT_FROM_IMAGES[img_name]
            add_text_slide(prs, t, bullets)
            if img_name == "image3.png":
                for extra_title, extra_bullets in LANGGRAPH_EXTRA_SLIDES:
                    add_text_slide(prs, extra_title, extra_bullets)

    for sec_title, sec_bullets in group_text_sections(blocks):
        add_text_slide(prs, sec_title, sec_bullets)

    for out in (OUT_DOCS, OUT_DESKTOP):
        prs.save(str(out))
        print(f"OK: {out} ({len(prs.slides)} slides)")


if __name__ == "__main__":
    main()
