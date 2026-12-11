# -*- coding: utf-8 -*-
"""生成「智能邮件处理工作流 × LangGraph」六阶段流程图。"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent / "diagrams" / "flowchart_workflow_email_langgraph.png"

W, H = 1500, 680
BG = (247, 249, 252)
STEP_COLORS = [
    (230, 246, 248),
    (232, 244, 252),
    (232, 244, 252),
    (242, 234, 248),
    (255, 243, 224),
    (230, 248, 235),
]
BORDER = (14, 124, 134)
TEXT = (45, 52, 64)
ACCENT = (14, 124, 134)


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
    draw.text((32, 22), "智能邮件处理工作流 × LangGraph（六阶段）", fill=BORDER, font=_font(28, True))

    stages = [
        ("① trigger", "绑定邮件\nemail_id"),
        ("② 邮件识别", "extract\n理解诉求"),
        ("③ RAG检索", "search\n知识库"),
        ("④ AI生成", "LLM+RAG\ndraft"),
        ("⑤ 人工审核", "暂停/恢复\nhuman_review"),
        ("⑥ 发送/归档", "auto_send\narchive"),
    ]
    xs = [30, 270, 510, 750, 990, 1230]
    bw, bh = 210, 130
    y = 110
    for i, ((title, body), x) in enumerate(zip(stages, xs)):
        draw.rounded_rectangle((x, y, x + bw, y + bh), radius=12, fill=STEP_COLORS[i], outline=BORDER, width=2)
        draw.text((x + 14, y + 16), title, fill=BORDER, font=_font(18, True))
        ty = y + 52
        for line in body.split("\n"):
            draw.text((x + 16, ty), line, fill=TEXT, font=_font(16))
            ty += 26
        if i < 5:
            ax, ay = x + bw, y + bh // 2
            bx = xs[i + 1]
            draw.line((ax, ay, bx, ay), fill=ACCENT, width=3)
            draw.polygon([(bx, ay), (bx - 12, ay - 7), (bx - 12, ay + 7)], fill=ACCENT)

    draw.rounded_rectangle((30, 290, 1470, 400), radius=12, fill=(255, 255, 255), outline=ACCENT, width=2)
    draw.text(
        (48, 310),
        "LangGraph：画布 JSON → build_and_run_workflow() → 每节点一个 Node → _run_step()",
        fill=TEXT,
        font=_font(18),
    )
    draw.text(
        (48, 345),
        "State：WorkflowRunState · context（email/RAG/draft）· logs · branch · status",
        fill=TEXT,
        font=_font(17),
    )
    draw.text(
        (48, 375),
        "入口 POST /workflow/{id}/run  ·  审核暂停 status=waiting_human  ·  恢复 POST /workflow/{id}/resume",
        fill=TEXT,
        font=_font(17),
    )

    draw.rounded_rectangle((30, 430, 1470, 640), radius=10, fill=(237, 244, 250), outline=BORDER, width=1)
    draw.text((48, 448), "与多 Agent 区别：路径由画布固定 · ai_generate 直接调 LLM · human_review 图内暂停", fill=TEXT, font=_font(17))
    draw.text((48, 485), "代码：workflow_runner.py · build_and_run_workflow · _run_step · resume_workflow_review", fill=TEXT, font=_font(16))
    draw.text((48, 520), "模板：智能邮件处理流程 trigger → email_recognize → rag_search → ai_generate → human_review → 发送/归档", fill=TEXT, font=_font(16))

    img.save(OUT)
    return OUT


if __name__ == "__main__":
    print(f"OK: {render()}")
