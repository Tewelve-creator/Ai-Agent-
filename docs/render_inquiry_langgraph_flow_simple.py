# -*- coding: utf-8 -*-
"""生成简化版「询价综合 × LangGraph」三步流程图。"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent / "diagrams" / "flowchart_inquiry_langgraph_simple.png"

W, H = 1400, 520
BG = (247, 249, 252)
STEP = [(232, 244, 252), (242, 234, 248), (255, 243, 224)]
BORDER = (46, 90, 135)
TEXT = (45, 52, 64)
ACCENT = (0, 150, 214)
PURPLE = (107, 63, 160)


def _font(size: int, bold: bool = False):
    for name in ("msyhbd.ttc" if bold else "msyh.ttc", "simhei.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render() -> Path:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    draw.text((36, 28), "询价综合任务 · 三步 + LangGraph", fill=BORDER, font=_font(30, True))

    steps = [
        ("① 规划 planner", "读任务\n选 Agent\n邮件+RAG+Excel"),
        ("② 执行 executor", "调 3 个模块 API\nextract · search · insight"),
        ("③ 合成 synthesis", "对外回复草稿\n内部风险 3 条"),
    ]
    xs = [80, 500, 920]
    for i, (title, body) in enumerate(steps):
        x = xs[i]
        draw.rounded_rectangle((x, 120, x + 340, 340), radius=16, fill=STEP[i], outline=BORDER, width=2)
        draw.text((x + 20, 140), title, fill=PURPLE if i == 0 else BORDER, font=_font(22, True))
        ty = 195
        for line in body.split("\n"):
            draw.text((x + 24, ty), line, fill=TEXT, font=_font(20))
            ty += 34
        if i < 2:
            ax, ay = x + 340, 230
            bx = xs[i + 1]
            draw.line((ax, ay, bx, ay), fill=ACCENT, width=4)
            draw.polygon([(bx, ay), (bx - 14, ay - 8), (bx - 14, ay + 8)], fill=ACCENT)

    # LangGraph 框
    draw.rounded_rectangle((200, 380, 1140, 470), radius=12, fill=(255, 255, 255), outline=ACCENT, width=2)
    draw.text(
        (220, 400),
        "LangGraph：START → planner → executor → END    State 传递 task / selected_agents / 各模块结果",
        fill=TEXT,
        font=_font(18),
    )
    draw.text(
        (220, 435),
        "入口 POST /agents/run  →  结束写草稿箱 [多Agent草稿]    代码 graph.py",
        fill=TEXT,
        font=_font(17),
    )

    img.save(OUT)
    return OUT


if __name__ == "__main__":
    print(f"OK: {render()}")
