# -*- coding: utf-8 -*-
"""PPT 统一视觉主题：配色、版式、页眉页脚。"""
from __future__ import annotations

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

# 配色
C_PRIMARY = RGBColor(0x1A, 0x3A, 0x5C)       # 深海军蓝
C_PRIMARY_MID = RGBColor(0x2E, 0x6B, 0xA4)   # 中蓝
C_ACCENT = RGBColor(0x00, 0x96, 0xD6)        # 亮蓝
C_AGENT = RGBColor(0x6B, 0x3F, 0xA0)         # 紫 - 多 Agent
C_WORKFLOW = RGBColor(0x0E, 0x7C, 0x86)      # 青 - 工作流
C_BG = RGBColor(0xF7, 0xF9, 0xFC)
C_BG_SOFT = RGBColor(0xED, 0xF2, 0xF7)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_TEXT = RGBColor(0x2D, 0x34, 0x40)
C_TEXT_MUTED = RGBColor(0x5C, 0x67, 0x73)
C_BORDER = RGBColor(0xD0, 0xDA, 0xE4)

FONT = "Microsoft YaHei"
SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)
MARGIN_L = Inches(0.55)
MARGIN_R = Inches(0.55)
HEADER_H = Inches(1.05)
FOOTER_Y = Inches(7.05)


def _rgb(r: int, g: int, b: int) -> RGBColor:
    return RGBColor(r, g, b)


def set_shape_fill(shape, color: RGBColor) -> None:
    fill = shape.fill
    fill.solid()
    fill.fore_color.rgb = color


def set_no_line(shape) -> None:
    shape.line.fill.background()


def style_paragraph(p, *, size: int, bold: bool = False, color: RGBColor = C_TEXT, align=None):
    p.font.name = FONT
    p.font.size = Pt(size)
    p.font.bold = bold
    p.font.color.rgb = color
    if align is not None:
        p.alignment = align


def apply_base_background(slide) -> None:
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_W, SLIDE_H)
    set_shape_fill(bg, C_BG)
    set_no_line(bg)
    # 发送到底层
    sp_tree = slide.shapes._spTree  # noqa: SLF001
    sp_tree.remove(bg._element)
    sp_tree.insert(2, bg._element)


def add_top_accent_bar(slide, color: RGBColor = C_PRIMARY) -> None:
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_W, Inches(0.08))
    set_shape_fill(bar, color)
    set_no_line(bar)


def add_footer(slide, page: int, total: int, *, label: str = "AI Agent 智能办公系统 · 工作流与多 Agent") -> None:
    # 底部分割线
    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, MARGIN_L, FOOTER_Y - Inches(0.06), SLIDE_W - MARGIN_L * 2, Pt(1))
    set_shape_fill(line, C_BORDER)
    set_no_line(line)

    left = slide.shapes.add_textbox(MARGIN_L, FOOTER_Y, Inches(8), Inches(0.28))
    lp = left.text_frame.paragraphs[0]
    lp.text = label
    style_paragraph(lp, size=9, color=C_TEXT_MUTED)

    right = slide.shapes.add_textbox(SLIDE_W - Inches(1.2), FOOTER_Y, Inches(0.8), Inches(0.28))
    rp = right.text_frame.paragraphs[0]
    rp.text = f"{page} / {total}"
    style_paragraph(rp, size=9, color=C_TEXT_MUTED, align=PP_ALIGN.RIGHT)


def add_cover_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    # 深色主背景
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_W, SLIDE_H)
    set_shape_fill(bg, C_PRIMARY)
    set_no_line(bg)

    # 装饰圆
    for x, y, size, alpha_color in [
        (Inches(9.5), Inches(-1.2), Inches(4.5), C_PRIMARY_MID),
        (Inches(-1.5), Inches(5.2), Inches(3.8), C_ACCENT),
    ]:
        circle = slide.shapes.add_shape(MSO_SHAPE.OVAL, x, y, size, size)
        set_shape_fill(circle, alpha_color)
        set_no_line(circle)
        circle.fill.transparency = 0.55

    # 左侧竖条
    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.85), Inches(1.6), Inches(0.12), Inches(2.4))
    set_shape_fill(stripe, C_ACCENT)
    set_no_line(stripe)

    title_box = slide.shapes.add_textbox(Inches(1.15), Inches(1.55), Inches(10.5), Inches(1.5))
    tp = title_box.text_frame.paragraphs[0]
    tp.text = "工作流与多 Agent 协同"
    style_paragraph(tp, size=40, bold=True, color=C_WHITE)

    sub_box = slide.shapes.add_textbox(Inches(1.15), Inches(3.05), Inches(10), Inches(0.6))
    sp = sub_box.text_frame.paragraphs[0]
    sp.text = "从 LangGraph 运行机制到真实业务落地"
    style_paragraph(sp, size=20, color=RGBColor(0xCC, 0xE4, 0xF7))

    tag_box = slide.shapes.add_textbox(Inches(1.15), Inches(4.0), Inches(10), Inches(0.45))
    tagp = tag_box.text_frame.paragraphs[0]
    tagp.text = "答辩汇报 · aioffice-system"
    style_paragraph(tagp, size=14, color=RGBColor(0xA8, 0xC8, 0xE0))

    chips = ["工作流 SOP", "LangGraph", "多 Agent 编排", "询价综合 Demo"]
    x = Inches(1.15)
    for chip in chips:
        w = Inches(0.35 + len(chip) * 0.22)
        pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, Inches(5.15), w, Inches(0.42))
        set_shape_fill(pill, C_PRIMARY_MID)
        set_no_line(pill)
        pill.adjustments[0] = 0.5
        tb = slide.shapes.add_textbox(x + Inches(0.12), Inches(5.2), w - Inches(0.24), Inches(0.35))
        cp = tb.text_frame.paragraphs[0]
        cp.text = chip
        style_paragraph(cp, size=11, color=C_WHITE, align=PP_ALIGN.CENTER)
        x += w + Inches(0.18)


def add_section_slide(
    prs: Presentation,
    title: str,
    subtitle: str = "",
    *,
    accent: RGBColor = C_ACCENT,
    page: int = 0,
    total: int = 0,
) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    apply_base_background(slide)
    add_top_accent_bar(slide, accent)

    panel = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.8), Inches(2.0), Inches(9.7), Inches(3.2))
    set_shape_fill(panel, C_WHITE)
    panel.line.color.rgb = C_BORDER
    panel.line.width = Pt(1)

    num_box = slide.shapes.add_textbox(Inches(2.2), Inches(2.35), Inches(8.8), Inches(0.5))
    if subtitle:
        np = num_box.text_frame.paragraphs[0]
        np.text = subtitle.upper() if subtitle.isascii() else subtitle
        style_paragraph(np, size=12, bold=True, color=accent)

    title_box = slide.shapes.add_textbox(Inches(2.2), Inches(2.95), Inches(8.8), Inches(1.2))
    tp = title_box.text_frame.paragraphs[0]
    tp.text = title
    style_paragraph(tp, size=34, bold=True, color=C_PRIMARY)

    deco = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(2.2), Inches(4.35), Inches(1.6), Inches(0.06))
    set_shape_fill(deco, accent)
    set_no_line(deco)

    if page and total:
        add_footer(slide, page, total)


def add_content_slide(
    prs: Presentation,
    title: str,
    bullets: list[str],
    *,
    page: int,
    total: int,
    accent: RGBColor = C_PRIMARY_MID,
) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    apply_base_background(slide)
    add_top_accent_bar(slide, accent)

    # 标题区白底卡片
    head = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, MARGIN_L, Inches(0.35), SLIDE_W - MARGIN_L * 2, Inches(0.82))
    set_shape_fill(head, C_WHITE)
    head.line.color.rgb = C_BORDER
    head.line.width = Pt(0.75)

    accent_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, MARGIN_L, Inches(0.35), Inches(0.07), Inches(0.82))
    set_shape_fill(accent_bar, accent)
    set_no_line(accent_bar)

    title_box = slide.shapes.add_textbox(MARGIN_L + Inches(0.25), Inches(0.48), SLIDE_W - MARGIN_L * 2 - Inches(0.4), Inches(0.6))
    tp = title_box.text_frame.paragraphs[0]
    tp.text = title
    style_paragraph(tp, size=24, bold=True, color=C_PRIMARY)

    # 正文卡片
    body_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_L, Inches(1.35), SLIDE_W - MARGIN_L * 2, Inches(5.45))
    set_shape_fill(body_card, C_WHITE)
    body_card.line.color.rgb = C_BORDER
    body_card.line.width = Pt(0.75)
    body_card.adjustments[0] = 0.04

    body = slide.shapes.add_textbox(MARGIN_L + Inches(0.35), Inches(1.55), SLIDE_W - MARGIN_L * 2 - Inches(0.7), Inches(5.1))
    tf = body.text_frame
    tf.word_wrap = True
    tf.clear()
    first = True
    for line in bullets:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.text = line
        p.space_after = Pt(6)
        if line.startswith("  ·") or line.startswith("   "):
            p.level = 1
            style_paragraph(p, size=15, color=C_TEXT_MUTED)
        elif line.startswith("①") or line.startswith("②") or line.startswith("③"):
            p.level = 0
            style_paragraph(p, size=17, bold=True, color=C_PRIMARY)
        elif line in ("特点：", "能力：", "举例 threshold=0.7：", "与 Top-K 区别："):
            p.level = 0
            style_paragraph(p, size=16, bold=True, color=C_TEXT)
        else:
            p.level = 0
            style_paragraph(p, size=17, color=C_TEXT)

    add_footer(slide, page, total)


def fit_picture_contain(
    prs: Presentation,
    slide,
    img_path,
    *,
    left: float,
    top: float,
    width: float,
    height: float,
) -> None:
    from pathlib import Path

    pic = slide.shapes.add_picture(str(img_path), left, top)
    max_w, max_h = width, height
    ratio = min(max_w / pic.width, max_h / pic.height)
    pic.width = int(pic.width * ratio)
    pic.height = int(pic.height * ratio)
    pic.left = int(left + (max_w - pic.width) / 2)
    pic.top = int(top + (max_h - pic.height) / 2)


def add_diagram_slide(
    prs: Presentation,
    img_path,
    caption: str,
    *,
    page: int,
    total: int,
    accent: RGBColor = C_ACCENT,
) -> None:
    from pathlib import Path

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    apply_base_background(slide)
    add_top_accent_bar(slide, accent)

    cap_box = slide.shapes.add_textbox(MARGIN_L, Inches(0.28), SLIDE_W - MARGIN_L * 2, Inches(0.55))
    cp = cap_box.text_frame.paragraphs[0]
    cp.text = caption
    style_paragraph(cp, size=22, bold=True, color=C_PRIMARY)

    frame = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        MARGIN_L,
        Inches(0.95),
        SLIDE_W - MARGIN_L * 2,
        Inches(5.85),
    )
    set_shape_fill(frame, C_WHITE)
    frame.line.color.rgb = C_BORDER
    frame.line.width = Pt(1)
    frame.adjustments[0] = 0.03

    pad = Inches(0.35)
    fit_picture_contain(
        prs,
        slide,
        Path(img_path),
        left=MARGIN_L + pad,
        top=Inches(0.95) + pad,
        width=SLIDE_W - MARGIN_L * 2 - pad * 2,
        height=Inches(5.85) - pad * 2,
    )

    hint = slide.shapes.add_textbox(MARGIN_L, Inches(6.95), SLIDE_W - MARGIN_L * 2, Inches(0.35))
    hp = hint.text_frame.paragraphs[0]
    hp.text = "架构示意 · 答辩讲解用"
    style_paragraph(hp, size=10, color=C_TEXT_MUTED, align=PP_ALIGN.RIGHT)

    add_footer(slide, page, total)


def add_title_only_slide(prs: Presentation, title: str, *, page: int, total: int) -> None:
    add_content_slide(prs, title, [], page=page, total=total)


def add_table_slide(
    prs: Presentation,
    title: str,
    headers: tuple[str, ...],
    rows: list[tuple[str, ...]],
    *,
    page: int,
    total: int,
    accent: RGBColor = C_PRIMARY_MID,
    col_widths: list | None = None,
) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    apply_base_background(slide)
    add_top_accent_bar(slide, accent)

    title_box = slide.shapes.add_textbox(MARGIN_L, Inches(0.32), SLIDE_W - MARGIN_L * 2, Inches(0.55))
    title_box.text_frame.paragraphs[0].text = title
    style_paragraph(title_box.text_frame.paragraphs[0], size=24, bold=True, color=C_PRIMARY)

    n_rows = len(rows) + 1
    n_cols = len(headers)
    table = slide.shapes.add_table(
        n_rows, n_cols, MARGIN_L, Inches(1.05), SLIDE_W - MARGIN_L * 2, Inches(5.75)
    ).table

    if col_widths:
        for j, w in enumerate(col_widths):
            table.columns[j].width = w

    def _cell(cell, text: str, *, bold: bool = False, size: int = 11, header: bool = False, center: bool = False):
        cell.text = ""
        p = cell.text_frame.paragraphs[0]
        p.text = text
        style_paragraph(
            p,
            size=size,
            bold=bold,
            color=C_WHITE if header else C_TEXT,
            align=PP_ALIGN.CENTER if center else PP_ALIGN.LEFT,
        )
        cell.text_frame.word_wrap = True
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        cell.margin_left = Inches(0.06)
        cell.margin_right = Inches(0.06)
        f = cell.fill
        f.solid()
        f.fore_color.rgb = accent if header else C_WHITE

    for j, h in enumerate(headers):
        _cell(table.cell(0, j), h, bold=True, size=12, header=True, center=(j == 0))

    for i, row in enumerate(rows, start=1):
        for j, val in enumerate(row):
            _cell(table.cell(i, j), val, size=11 if j else 11, bold=(j == 0), center=(j == 0))
            if j == 0:
                f = table.cell(i, j).fill
                f.solid()
                f.fore_color.rgb = C_BG_SOFT

    add_footer(slide, page, total)


def add_code_slide(
    prs: Presentation,
    title: str,
    code: str,
    *,
    page: int,
    total: int,
    filepath: str = "",
    accent: RGBColor = C_PRIMARY_MID,
    font_size: int = 13,
) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    apply_base_background(slide)
    add_top_accent_bar(slide, accent)

    title_box = slide.shapes.add_textbox(MARGIN_L, Inches(0.28), SLIDE_W - MARGIN_L * 2, Inches(0.5))
    title_box.text_frame.paragraphs[0].text = title
    style_paragraph(title_box.text_frame.paragraphs[0], size=22, bold=True, color=C_PRIMARY)

    if filepath:
        fp = slide.shapes.add_textbox(MARGIN_L, Inches(0.72), SLIDE_W - MARGIN_L * 2, Inches(0.28))
        fp.text_frame.paragraphs[0].text = filepath
        style_paragraph(fp.text_frame.paragraphs[0], size=11, color=C_TEXT_MUTED)

    top = Inches(1.02) if filepath else Inches(0.88)
    code_h = Inches(6.15) if filepath else Inches(6.3)
    panel = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_L, top, SLIDE_W - MARGIN_L * 2, code_h
    )
    panel.fill.solid()
    panel.fill.fore_color.rgb = RGBColor(0x1E, 0x1E, 0x1E)
    panel.line.color.rgb = RGBColor(0x3C, 0x3C, 0x3C)
    panel.line.width = Pt(1)
    panel.adjustments[0] = 0.02

    box = slide.shapes.add_textbox(
        MARGIN_L + Inches(0.22), top + Inches(0.18), SLIDE_W - MARGIN_L * 2 - Inches(0.44), code_h - Inches(0.36)
    )
    tf = box.text_frame
    tf.word_wrap = True
    tf.clear()
    lines = code.rstrip("\n").split("\n")
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line if line else " "
        p.font.name = "Consolas"
        p.font.size = Pt(font_size)
        p.font.color.rgb = RGBColor(0xD4, 0xD4, 0xD4)
        p.space_after = Pt(1)
        p.space_before = Pt(0)

    add_footer(slide, page, total)

