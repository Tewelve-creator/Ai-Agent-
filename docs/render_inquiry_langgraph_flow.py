# -*- coding: utf-8 -*-
"""生成「询价综合 × LangGraph」流程架构 PNG。"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent / "diagrams" / "flowchart_inquiry_langgraph.png"

W, H = 1600, 720
BG = (247, 249, 252)
BOX = (232, 244, 252)
BOX_AGENT = (242, 234, 248)
BOX_API = (230, 246, 248)
BOX_OUT = (255, 243, 224)
BORDER = (46, 90, 135)
TEXT = (45, 52, 64)
ACCENT = (0, 150, 214)
PURPLE = (107, 63, 160)


def _font(size: int, bold: bool = False):
    for name in ("msyhbd.ttc" if bold else "msyh.ttc", "simhei.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _box(draw, xy, text, fill, fs=20, bold=False):
    x1, y1, x2, y2 = xy
    draw.rounded_rectangle(xy, radius=12, fill=fill, outline=BORDER, width=2)
    font = _font(fs, bold)
    lines = text.split("\n")
    lh = fs + 8
    ty = y1 + ((y2 - y1) - lh * len(lines)) // 2
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        draw.text(((x1 + x2 - tw) // 2, ty), line, fill=TEXT, font=font)
        ty += lh


def _arrow(draw, x1, y1, x2, y2, label: str = ""):
    draw.line((x1, y1, x2, y2), fill=ACCENT, width=3)
    if x2 > x1:
        draw.polygon([(x2, y2), (x2 - 12, y2 - 6), (x2 - 12, y2 + 6)], fill=ACCENT)
    elif y2 > y1:
        draw.polygon([(x2, y2), (x2 - 6, y2 - 12), (x2 + 6, y2 - 12)], fill=ACCENT)
    if label:
        font = _font(16)
        draw.text(((x1 + x2) // 2 - 40, (y1 + y2) // 2 - 22), label, fill=PURPLE, font=font)


def render() -> Path:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    title_font = _font(28, True)
    draw.text((40, 24), "询价综合任务 × LangGraph 实现链路", fill=BORDER, font=title_font)

    # Row1: input → invoke → LangGraph box
    _box(draw, (40, 100, 220, 170), "用户输入\ntask + email_id\n+ file_id", BOX, 18)
    _box(draw, (260, 110, 420, 160), "POST\n/agents/run", BOX_API, 17)
    _box(draw, (460, 80, 720, 190), "LangGraph\ngraph.invoke()", BOX_AGENT, 20, True)

    _arrow(draw, 220, 135, 260, 135)
    _arrow(draw, 420, 135, 460, 135)

    # planner / executor inside langgraph area
    _box(draw, (480, 220, 680, 290), "Node: planner\nPlan · 选 Agent", BOX_AGENT, 17, True)
    _box(draw, (480, 310, 680, 380), "Node: executor\nExecute · 调 API", BOX_AGENT, 17, True)
    _arrow(draw, 580, 190, 580, 220, "State")
    _arrow(draw, 580, 290, 580, 310, "selected_agents")

    # APIs
    _box(draw, (760, 210, 980, 270), "email_agent\nextract + reply", BOX_API, 17)
    _box(draw, (760, 290, 980, 350), "rag_agent\nsearch pricing", BOX_API, 17)
    _box(draw, (760, 370, 980, 430), "excel_agent\ninsight", BOX_API, 17)
    _arrow(draw, 680, 255, 760, 240)
    _arrow(draw, 680, 345, 760, 320)
    _arrow(draw, 680, 345, 760, 400)

    # synthesis
    _box(draw, (1020, 260, 1280, 360), "synthesis 合成\n对外草稿\n+ 内部风险 3 条", BOX_OUT, 18, True)
    _arrow(draw, 980, 240, 1020, 290)
    _arrow(draw, 980, 320, 1020, 310)
    _arrow(draw, 980, 400, 1020, 330)

    # output
    _box(draw, (1320, 260, 1560, 360), "邮件草稿箱\n[多Agent草稿]\n+ summary", BOX_OUT, 18, True)
    _arrow(draw, 1280, 310, 1320, 310)

    # State note
    note_font = _font(16)
    draw.text(
        (40, 440),
        "OrchestratorState：task · selected_agents · email/rag/excel_result · inquiry_synthesis · step_logs",
        fill=TEXT,
        font=note_font,
    )
    draw.text(
        (40, 480),
        "代码：backend/app/agents/orchestrator/graph.py → build_orchestrator() · planner · executor · run_multi_agent_task()",
        fill=TEXT,
        font=note_font,
    )

    img.save(OUT)
    return OUT


if __name__ == "__main__":
    p = render()
    print(f"OK: {p}")
