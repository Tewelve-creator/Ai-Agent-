# -*- coding: utf-8 -*-
"""生成「工作流与多 Agent：业务问题与对策」单页 PPT，并追加到 v6 → v7。"""
from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

DOCS = Path(__file__).resolve().parent
SRC = DOCS / "文字文稿1_汇报_v6.pptx"
OUT_DOCS = DOCS / "文字文稿1_汇报_v7.pptx"
OUT_DESKTOP = Path.home() / "Desktop" / "文字文稿1_汇报_v7.pptx"
STANDALONE = DOCS / "工作流与多Agent_问题与对策_单页.pptx"

TITLE = "工作流与多 Agent：真实业务中的问题与对策"

ROWS: list[tuple[str, str, str]] = [
    (
        "共性",
        "幻觉 / 编造报价与交付承诺",
        "RAG 阈值过滤；生成内容引用 extract/RAG/Excel 来源；对外草稿与内部风险分离；发送前人工审核",
    ),
    (
        "共性",
        "成本高、响应慢、Token 浪费",
        "规划用小模型、生成用强模型；extract/检索结果缓存；规则能覆盖则不走 LLM；非实时任务异步队列",
    ),
    (
        "共性",
        "LLM 超时、429 限流、服务不可用",
        "指数退避重试；planner/AI 生成规则兜底；关键节点失败暂停而非静默占位发送",
    ),
    (
        "工作流",
        "画布固定，但邮件/知识库输入不齐 → 节点 mock",
        "运行前校验账号与 email_id；缺参走告警或人工审核分支；节点输出写入 context 供下游只读",
    ),
    (
        "工作流",
        "长流程中断、人工审核等待丢状态",
        "human_review 暂停落盘 + Checkpointer 快照；run_id 全链路日志；审核超时 escalation",
    ),
    (
        "工作流",
        "AI 草稿未经审核自动外发",
        "高风险 SOP 强制「人工审核」节点；审核页展示原文/RAG/表格摘要；发送审计留痕",
    ),
    (
        "多 Agent",
        "planner 选错 / 漏选 Agent",
        "LLM 规划 + 关键词规则双轨；询价/PPT 等任务模板固定组合；返回 planner_source 与 reason",
    ),
    (
        "多 Agent",
        "缺 file_id/email_id 仍显示「已完成」",
        "API 前置必填校验；executor 区分 real/mock；询价三源 synthesis + 动态风险 3 条",
    ),
]


def _set_cell_text(cell, text: str, *, bold: bool = False, size: int = 11, align_center: bool = False):
    cell.text = ""
    p = cell.text_frame.paragraphs[0]
    p.text = text
    p.font.size = Pt(size)
    p.font.bold = bold
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER if align_center else PP_ALIGN.LEFT
    cell.text_frame.word_wrap = True
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    cell.margin_left = Inches(0.06)
    cell.margin_right = Inches(0.06)
    cell.margin_top = Inches(0.04)
    cell.margin_bottom = Inches(0.04)


def _style_header_row(table):
    for j in range(3):
        cell = table.cell(0, j)
        fill = cell.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor(0x1F, 0x4E, 0x79)
        for p in cell.text_frame.paragraphs:
            p.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)


def _style_body_rows(table, n_rows: int):
    for i in range(1, n_rows):
        dim = table.cell(i, 0).text.strip()
        for j in range(3):
            cell = table.cell(i, j)
            fill = cell.fill
            fill.solid()
            if dim == "工作流":
                fill.fore_color.rgb = RGBColor(0xE8, 0xF4, 0xFC)
            elif dim == "多 Agent":
                fill.fore_color.rgb = RGBColor(0xF3, 0xE8, 0xFC)
            else:
                fill.fore_color.rgb = RGBColor(0xF5, 0xF5, 0xF5)


def add_problems_slide(prs: Presentation) -> None:
    layout = prs.slide_layouts[6]  # blank
    slide = prs.slides.add_slide(layout)

    # 标题
    title_box = slide.shapes.add_textbox(Inches(0.4), Inches(0.25), Inches(12.5), Inches(0.55))
    tf = title_box.text_frame
    tf.text = TITLE
    p = tf.paragraphs[0]
    p.font.size = Pt(26)
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    p.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)

    # 副标题
    sub = slide.shapes.add_textbox(Inches(0.4), Inches(0.78), Inches(12.5), Inches(0.35))
    stf = sub.text_frame
    stf.text = "生产落地：控不确定性 · 保合规 · 可观测 · 人机协同"
    sp = stf.paragraphs[0]
    sp.font.size = Pt(13)
    sp.font.name = "Microsoft YaHei"
    sp.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    n_rows = len(ROWS) + 1
    n_cols = 3
    left, top, width, height = Inches(0.35), Inches(1.15), Inches(12.6), Inches(5.95)
    table = slide.shapes.add_table(n_rows, n_cols, left, top, width, height).table

    col_widths = [Inches(1.05), Inches(3.35), Inches(8.2)]
    for j, w in enumerate(col_widths):
        table.columns[j].width = w

    headers = ("维度", "典型问题", "细化对策")
    for j, h in enumerate(headers):
        _set_cell_text(table.cell(0, j), h, bold=True, size=12, align_center=(j == 0))

    for i, (dim, problem, solution) in enumerate(ROWS, start=1):
        _set_cell_text(table.cell(i, 0), dim, bold=True, size=11, align_center=True)
        _set_cell_text(table.cell(i, 1), problem, size=11)
        _set_cell_text(table.cell(i, 2), solution, size=10)

    _style_header_row(table)
    _style_body_rows(table, n_rows)

    # 页脚
    foot = slide.shapes.add_textbox(Inches(0.4), Inches(7.1), Inches(12.5), Inches(0.3))
    fp = foot.text_frame.paragraphs[0]
    fp.text = "口诀：工作流管流程与审核闸门 · 多 Agent 管任务拆解与模块协同 · 对外动作必须可追溯"
    fp.font.size = Pt(11)
    fp.font.name = "Microsoft YaHei"
    fp.font.italic = True
    fp.font.color.rgb = RGBColor(0x44, 0x44, 0x44)
    fp.alignment = PP_ALIGN.CENTER


def main() -> None:
    # 独立单页
    standalone = Presentation()
    standalone.slide_width = Inches(13.333)
    standalone.slide_height = Inches(7.5)
    add_problems_slide(standalone)
    standalone.save(str(STANDALONE))

    # 追加到 v6
    if SRC.exists():
        prs = Presentation(str(SRC))
        add_problems_slide(prs)
        for out in (OUT_DOCS, OUT_DESKTOP):
            prs.save(str(out))
            print(f"OK: {out} ({len(prs.slides)} slides)")
    else:
        print(f"WARN: {SRC} not found, only standalone saved")

    print(f"OK: {STANDALONE}")


if __name__ == "__main__":
    main()
