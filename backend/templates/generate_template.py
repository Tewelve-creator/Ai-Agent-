"""
生成高质量 PPT 模板：AI 大模型在企业数字化转型中的应用与实践
用于替代/补充现有 PPT Agent 的默认样例，遵循 docs/ppt-agent-skill-config.md 设计规范。
"""

from pathlib import Path

from pptx import Presentation
from pptx.chart.data import ChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt
from pptx.oxml.ns import qn
from pptx.oxml import parse_xml

try:
    from pptx.oxml import OxmlElement
except ImportError:
    from pptx.oxml.xmlchemy import OxmlElement

# 输出路径
OUTPUT = Path(__file__).with_suffix(".pptx")

# 设计 tokens：科技蓝深色主题
COLORS = {
    "bg": RGBColor(0x0B, 0x12, 0x20),
    "bg_alt": RGBColor(0x11, 0x1A, 0x2E),
    "card": RGBColor(0x16, 0x22, 0x3A),
    "card_border": RGBColor(0x24, 0x4A, 0x7A),
    "accent": RGBColor(0x36, 0x7B, 0xFE),
    "accent_soft": RGBColor(0x1A, 0x3A, 0x7A),
    "title": RGBColor(0xFF, 0xFF, 0xFF),
    "body": RGBColor(0xE8, 0xF0, 0xFA),
    "muted": RGBColor(0xCB, 0xD5, 0xE1),
    "green": RGBColor(0x34, 0xD3, 0x99),
    "orange": RGBColor(0xFB, 0x92, 0x3C),
}

FONT = "Microsoft YaHei"
SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)


def set_text_style(run, size, bold=False, color=None, font_name=FONT):
    run.font.name = font_name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color or COLORS["body"]
    # 设置东亚字体（兼容 python-pptx）
    try:
        rPr = run._r.get_or_add_rPr()
        ea = rPr.find(qn("a:ea"))
        if ea is None:
            ea = OxmlElement("a:ea")
            rPr.append(ea)
        ea.set("typeface", font_name)
    except Exception:
        pass


def add_textbox(slide, left, top, width, height, text, size=16, bold=False,
                color=None, align=PP_ALIGN.LEFT, valign=MSO_ANCHOR.MIDDLE,
                font_name=FONT):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    tf.auto_size = None
    tf.vertical_anchor = valign
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    set_text_style(run, size, bold, color, font_name)
    return box


def add_card(slide, left, top, width, height, fill=None, line=None, alpha=None):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill or COLORS["card"]
    shape.line.color.rgb = line or COLORS["card_border"]
    shape.line.width = Pt(1)
    # send to back
    spTree = slide.shapes._spTree
    sp = shape._element
    spTree.remove(sp)
    spTree.insert(2, sp)
    return shape


def add_rounded_card(slide, left, top, width, height, fill=None, line=None):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill or COLORS["card"]
    if line:
        shape.line.color.rgb = line
        shape.line.width = Pt(1)
    else:
        shape.line.fill.background()
    spTree = slide.shapes._spTree
    sp = shape._element
    spTree.remove(sp)
    spTree.insert(2, sp)
    return shape


def add_bullet(slide, left, top, width, height, title, desc, icon_text, idx=0):
    add_rounded_card(slide, left, top, width, height)
    # icon badge
    icon_size = Inches(0.38)
    icon = slide.shapes.add_shape(MSO_SHAPE.OVAL, left + Inches(0.14), top + Inches(0.14), icon_size, icon_size)
    icon.fill.solid()
    icon.fill.fore_color.rgb = COLORS["accent"]
    icon.line.fill.background()
    add_textbox(slide, left + Inches(0.14), top + Inches(0.14), icon_size, icon_size,
                icon_text, size=14, bold=True, color=COLORS["title"], align=PP_ALIGN.CENTER)
    # title
    add_textbox(slide, left + Inches(0.62), top + Inches(0.12), width - Inches(0.8), Inches(0.3),
                title, size=15, bold=True, color=COLORS["title"])
    # desc
    add_textbox(slide, left + Inches(0.62), top + Inches(0.42), width - Inches(0.8), height - Inches(0.5),
                desc, size=12, color=COLORS["muted"])


def add_slide_bg(slide, dark=True):
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), SLIDE_W, SLIDE_H)
    bg.fill.solid()
    bg.fill.fore_color.rgb = COLORS["bg"]
    bg.line.fill.background()
    spTree = slide.shapes._spTree
    sp = bg._element
    spTree.remove(sp)
    spTree.insert(2, sp)


def add_decor_circles(slide):
    c1 = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(9.2), Inches(-1.2), Inches(5.5), Inches(5.5))
    c1.fill.solid()
    c1.fill.fore_color.rgb = COLORS["accent"]
    c1.fill.transparency = 0.92
    c1.line.fill.background()
    c2 = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(10.8), Inches(4.2), Inches(3.2), Inches(3.2))
    c2.fill.solid()
    c2.fill.fore_color.rgb = COLORS["accent"]
    c2.fill.transparency = 0.9
    c2.line.fill.background()


def add_left_accent(slide):
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.22), SLIDE_H)
    bar.fill.solid()
    bar.fill.fore_color.rgb = COLORS["accent"]
    bar.line.fill.background()


def add_top_line(slide, left=Inches(0.85), top=Inches(1.35), width=Inches(3.2)):
    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, Inches(0.06))
    line.fill.solid()
    line.fill.fore_color.rgb = COLORS["accent"]
    line.line.fill.background()


def set_slide_notes(slide, text):
    notes_slide = slide.notes_slide
    text_frame = notes_slide.notes_text_frame
    text_frame.text = text


def create_presentation():
    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H
    blank = prs.slide_layouts[6]

    # ============================================================
    # Slide 1: Cover
    # ============================================================
    slide = prs.slides.add_slide(blank)
    add_slide_bg(slide)
    add_decor_circles(slide)
    add_left_accent(slide)

    add_textbox(slide, Inches(0.95), Inches(1.15), Inches(8.5), Inches(0.4),
                "AI AGENT OFFICE", size=13, bold=True, color=COLORS["muted"], align=PP_ALIGN.LEFT)
    add_textbox(slide, Inches(0.95), Inches(1.8), Inches(10.5), Inches(1.6),
                "AI 大模型在企业数字化转型中的应用与实践",
                size=40, bold=True, color=COLORS["title"], align=PP_ALIGN.LEFT)
    add_textbox(slide, Inches(0.95), Inches(3.65), Inches(10), Inches(0.7),
                "驱动智能创新，加速业务增长", size=20, color=COLORS["body"], align=PP_ALIGN.LEFT)
    add_textbox(slide, Inches(0.95), Inches(4.6), Inches(10), Inches(0.45),
                "汇报人：Admin  ·  2026 / 08 / 21", size=14, color=COLORS["muted"], align=PP_ALIGN.LEFT)

    # bottom bar
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(6.85), SLIDE_W, Inches(0.65))
    bar.fill.solid()
    bar.fill.fore_color.rgb = COLORS["accent"]
    bar.line.fill.background()
    add_textbox(slide, Inches(0.95), Inches(6.85), Inches(12), Inches(0.65),
                "AI Agent 智能自动化办公系统  ·  自动生成",
                size=12, bold=True, color=COLORS["title"], align=PP_ALIGN.LEFT)

    set_slide_notes(slide,
        "开场 30 秒：欢迎 + 点题。本 PPT 围绕 AI 大模型在企业数字化转型中的趋势、场景、架构、落地方法、价值与风险展开，最后给出行动建议。")

    # ============================================================
    # Slide 2: TOC
    # ============================================================
    slide = prs.slides.add_slide(blank)
    add_slide_bg(slide)
    add_left_accent(slide)
    add_top_line(slide)
    add_decor_circles(slide)

    add_textbox(slide, Inches(0.9), Inches(0.45), Inches(10), Inches(0.7),
                "目录 CONTENTS", size=30, bold=True, color=COLORS["title"], align=PP_ALIGN.LEFT)

    toc_items = [
        ("01", "背景与趋势", "大模型进入规模化生产阶段"),
        ("02", "核心应用场景", "知识、流程、决策与协同"),
        ("03", "技术架构路径", "数据 · 模型 · 应用三层落地"),
        ("04", "落地实施方法", "从试点到规模化的四步法"),
        ("05", "价值与风险治理", "效率提升与合规可控并重"),
        ("06", "总结与展望", "从工具到生产力系统"),
    ]
    card_w = Inches(5.85)
    card_h = Inches(1.05)
    start_x = [Inches(0.75), Inches(6.73)]
    start_y = Inches(1.55)
    gap_y = Inches(1.15)
    for i, (num, title, sub) in enumerate(toc_items):
        col = i % 2
        row = i // 2
        x = start_x[col]
        y = start_y + row * gap_y
        add_rounded_card(slide, x, y, card_w, card_h)
        add_textbox(slide, x + Inches(0.22), y + Inches(0.22), Inches(0.58), Inches(0.58),
                    num, size=15, bold=True, color=COLORS["accent"], align=PP_ALIGN.CENTER)
        add_textbox(slide, x + Inches(0.95), y + Inches(0.15), card_w - Inches(1.2), Inches(0.35),
                    title, size=16, bold=True, color=COLORS["title"])
        add_textbox(slide, x + Inches(0.95), y + Inches(0.52), card_w - Inches(1.2), Inches(0.35),
                    sub, size=12, color=COLORS["muted"])

    set_slide_notes(slide,
        "用 20 秒快速过目录：背景 → 场景 → 架构 → 落地 → 价值风险 → 总结。让观众建立整体心理地图。")

    # ============================================================
    # Slide 3: Background & Trends (with chart)
    # ============================================================
    slide = prs.slides.add_slide(blank)
    add_slide_bg(slide)
    add_left_accent(slide)
    add_top_line(slide)

    add_textbox(slide, Inches(0.85), Inches(0.45), Inches(0.7), Inches(0.7),
                "◆", size=22, bold=True, color=COLORS["title"], align=PP_ALIGN.CENTER)
    add_textbox(slide, Inches(1.75), Inches(0.48), Inches(10.2), Inches(0.7),
                "背景与趋势：大模型进入规模化生产阶段",
                size=26, bold=True, color=COLORS["title"], align=PP_ALIGN.LEFT)

    # left bullets
    bullets = [
        ("知识检索效率提升 3×", "问答与文档理解能力显著增强"),
        ("流程处理成本下降 40%", "审批、工单、报告等场景自动化"),
        ("24/7 智能服务覆盖", "客服与内部助手全天候在线"),
        ("90%+ 试点满意度", "业务侧可感知的体验提升"),
    ]
    for i, (title, desc) in enumerate(bullets):
        y = Inches(1.55) + i * Inches(1.15)
        add_rounded_card(slide, Inches(0.75), y, Inches(6.0), Inches(1.0))
        add_textbox(slide, Inches(0.98), y + Inches(0.08), Inches(0.35), Inches(0.35),
                    "●", size=11, bold=True, color=COLORS["accent"], align=PP_ALIGN.CENTER)
        add_textbox(slide, Inches(1.45), y + Inches(0.08), Inches(5.0), Inches(0.32),
                    title, size=14, bold=True, color=COLORS["title"])
        add_textbox(slide, Inches(1.45), y + Inches(0.44), Inches(5.0), Inches(0.45),
                    desc, size=12, color=COLORS["muted"])

    # right chart
    chart_data = ChartData()
    chart_data.categories = ["2024", "2025", "2026"]
    chart_data.add_series("人工处理", (100, 85, 60))
    chart_data.add_series("AI 辅助", (20, 35, 55))

    x, y, cx, cy = Inches(7.0), Inches(1.55), Inches(5.5), Inches(4.6)
    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, cx, cy, chart_data
    ).chart
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.BOTTOM
    chart.category_axis.tick_labels.font.size = Pt(11)
    chart.value_axis.tick_labels.font.size = Pt(11)
    chart.chart_title.text_frame.text = "流程处理人时变化趋势"
    chart.chart_title.text_frame.paragraphs[0].font.size = Pt(13)
    chart.chart_title.text_frame.paragraphs[0].font.color.rgb = COLORS["title"]

    set_slide_notes(slide,
        "先讲趋势：大模型从 Demo 进入生产。再用左侧 4 个量化指标建立可信度，右侧柱状图展示人时下降与 AI 辅助上升。")

    # ============================================================
    # Slide 4: Core Scenarios
    # ============================================================
    slide = prs.slides.add_slide(blank)
    add_slide_bg(slide)
    add_left_accent(slide)
    add_top_line(slide)

    add_textbox(slide, Inches(0.85), Inches(0.45), Inches(0.7), Inches(0.7),
                "◆", size=22, bold=True, color=COLORS["title"], align=PP_ALIGN.CENTER)
    add_textbox(slide, Inches(1.75), Inches(0.48), Inches(10.2), Inches(0.7),
                "核心应用场景：知识、流程、决策与协同",
                size=26, bold=True, color=COLORS["title"], align=PP_ALIGN.LEFT)

    scenarios = [
        ("知识问答与文档理解", "制度、合同、研报秒级检索；多文档对比与要点抽取", COLORS["accent"]),
        ("数据分析与报告生成", "自然语言问数、自动制表制图、周报/经营分析草稿", COLORS["green"]),
        ("流程编排与 Agent 协同", "解析 → 决策建议 → 起草 → 审核，嵌入审批流", COLORS["orange"]),
        ("员工助手与客户服务", "统一入口完成咨询、工单初判、话术建议，7×24 响应", COLORS["accent"]),
    ]
    card_w = Inches(5.85)
    card_h = Inches(2.2)
    start_x = [Inches(0.75), Inches(6.73)]
    start_y = Inches(1.45)
    gap_y = Inches(2.35)
    for i, (title, desc, accent) in enumerate(scenarios):
        col = i % 2
        row = i // 2
        x = start_x[col]
        y = start_y + row * gap_y
        add_rounded_card(slide, x, y, card_w, card_h)
        top_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, card_w, Inches(0.08))
        top_bar.fill.solid()
        top_bar.fill.fore_color.rgb = accent
        top_bar.line.fill.background()
        add_textbox(slide, x + Inches(0.22), y + Inches(0.28), card_w - Inches(0.44), Inches(0.45),
                    title, size=18, bold=True, color=COLORS["title"])
        add_textbox(slide, x + Inches(0.22), y + Inches(0.82), card_w - Inches(0.44), Inches(1.2),
                    desc, size=13, color=COLORS["body"])

    set_slide_notes(slide,
        "四个场景对应企业四大痛点：找知识慢、做分析累、跑流程长、服务响应差。每点讲 30 秒，用一句话价值主张收尾。")

    # ============================================================
    # Slide 5: Architecture
    # ============================================================
    slide = prs.slides.add_slide(blank)
    add_slide_bg(slide)
    add_left_accent(slide)
    add_top_line(slide)

    add_textbox(slide, Inches(0.85), Inches(0.45), Inches(0.7), Inches(0.7),
                "◆", size=22, bold=True, color=COLORS["title"], align=PP_ALIGN.CENTER)
    add_textbox(slide, Inches(1.75), Inches(0.48), Inches(10.2), Inches(0.7),
                "技术架构路径：数据 · 模型 · 应用三层落地",
                size=26, bold=True, color=COLORS["title"], align=PP_ALIGN.LEFT)

    layers = [
        ("应用层", "办公助手 / PPT / 文档、流程嵌入与审批、监控审计回放", COLORS["green"]),
        ("模型层", "通用大模型接入、领域微调 / Prompt、Tool Calling / Agent", COLORS["accent"]),
        ("数据层", "企业知识库 / RAG、权限与脱敏、向量检索与缓存", COLORS["orange"]),
    ]
    for i, (title, desc, color) in enumerate(layers):
        y = Inches(1.5) + i * Inches(1.75)
        # layer block
        block = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.2), y, Inches(10.9), Inches(1.35))
        block.fill.solid()
        block.fill.fore_color.rgb = COLORS["card"]
        block.line.color.rgb = color
        block.line.width = Pt(2)
        # arrow down
        if i < 2:
            arrow = slide.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Inches(6.35), y + Inches(1.35), Inches(0.6), Inches(0.45))
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = color
            arrow.line.fill.background()
        add_textbox(slide, Inches(1.5), y + Inches(0.15), Inches(2.5), Inches(0.5),
                    title, size=18, bold=True, color=color)
        add_textbox(slide, Inches(1.5), y + Inches(0.62), Inches(10.3), Inches(0.6),
                    desc, size=13, color=COLORS["body"])

    set_slide_notes(slide,
        "三层架构层层可观测、可替换。数据层重治理，模型层重能力，应用层重体验。强调数据与治理必须同步建设。")

    # ============================================================
    # Slide 6: Implementation
    # ============================================================
    slide = prs.slides.add_slide(blank)
    add_slide_bg(slide)
    add_left_accent(slide)
    add_top_line(slide)

    add_textbox(slide, Inches(0.85), Inches(0.45), Inches(0.7), Inches(0.7),
                "◆", size=22, bold=True, color=COLORS["title"], align=PP_ALIGN.CENTER)
    add_textbox(slide, Inches(1.75), Inches(0.48), Inches(10.2), Inches(0.7),
                "落地实施方法：从试点到规模化的四步法",
                size=26, bold=True, color=COLORS["title"], align=PP_ALIGN.LEFT)

    steps = [
        ("01", "选型试点", "选 1–2 个高频场景，定义可量化的成功指标", COLORS["accent"]),
        ("02", "数据就绪", "清洗权限、构建知识库与评测集", COLORS["green"]),
        ("03", "流程嵌入", "接入现有系统，保持人工在环审核", COLORS["orange"]),
        ("04", "规模推广", "模板化复制，建立运营与治理机制", COLORS["accent"]),
    ]
    # horizontal timeline
    line_y = Inches(3.0)
    timeline = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1.0), line_y, Inches(11.3), Inches(0.04))
    timeline.fill.solid()
    timeline.fill.fore_color.rgb = COLORS["card_border"]
    timeline.line.fill.background()

    step_gap = Inches(11.3) / 4
    for i, (num, title, desc, color) in enumerate(steps):
        x = Inches(1.0) + i * step_gap + step_gap / 2 - Inches(0.75)
        # node
        node = slide.shapes.add_shape(MSO_SHAPE.OVAL, x, line_y - Inches(0.18), Inches(0.4), Inches(0.4))
        node.fill.solid()
        node.fill.fore_color.rgb = color
        node.line.fill.background()
        add_textbox(slide, x, line_y - Inches(0.18), Inches(0.4), Inches(0.4),
                    num, size=10, bold=True, color=COLORS["title"], align=PP_ALIGN.CENTER)
        # title & desc below
        add_textbox(slide, x - Inches(0.6), line_y + Inches(0.35), Inches(2.7), Inches(0.4),
                    title, size=15, bold=True, color=COLORS["title"], align=PP_ALIGN.CENTER)
        add_textbox(slide, x - Inches(0.6), line_y + Inches(0.82), Inches(2.7), Inches(1.3),
                    desc, size=11, color=COLORS["muted"], align=PP_ALIGN.CENTER)

    # bottom principle
    add_rounded_card(slide, Inches(0.75), Inches(5.4), Inches(11.8), Inches(1.4))
    add_textbox(slide, Inches(1.0), Inches(5.55), Inches(11.3), Inches(0.35),
                "关键原则", size=14, bold=True, color=COLORS["accent"])
    add_textbox(slide, Inches(1.0), Inches(5.92), Inches(11.3), Inches(0.75),
                "场景驱动：先高频痛点，再谈平台  ·  架构先行：数据与治理同步建设  ·  人机协同：Agent + 人工在环闭环",
                size=13, color=COLORS["body"])

    set_slide_notes(slide,
        "四步法按时间线讲解。强调不要一开始做平台，而是从一个高频痛点跑通闭环，再规模化复制。")

    # ============================================================
    # Slide 7: Value & Risk Governance
    # ============================================================
    slide = prs.slides.add_slide(blank)
    add_slide_bg(slide)
    add_left_accent(slide)
    add_top_line(slide)

    add_textbox(slide, Inches(0.85), Inches(0.45), Inches(0.7), Inches(0.7),
                "◆", size=22, bold=True, color=COLORS["title"], align=PP_ALIGN.CENTER)
    add_textbox(slide, Inches(1.75), Inches(0.48), Inches(10.2), Inches(0.7),
                "价值评估与风险治理：效率提升与合规可控并重",
                size=26, bold=True, color=COLORS["title"], align=PP_ALIGN.LEFT)

    # left value
    add_rounded_card(slide, Inches(0.75), Inches(1.45), Inches(5.85), Inches(5.2))
    add_textbox(slide, Inches(1.0), Inches(1.65), Inches(5.3), Inches(0.45),
                "价值指标", size=17, bold=True, color=COLORS["green"])
    value_items = [
        "效率：文档处理与报告撰写人时显著下降",
        "质量：统一话术与模板，减少信息遗漏",
        "体验：员工/客户自助解决率提升",
        "创新：业务人员可快速试错新流程",
    ]
    for i, item in enumerate(value_items):
        add_textbox(slide, Inches(1.0), Inches(2.2) + i * Inches(0.75), Inches(5.3), Inches(0.6),
                    f"✓ {item}", size=13, color=COLORS["body"])

    # right risk
    add_rounded_card(slide, Inches(6.73), Inches(1.45), Inches(5.85), Inches(5.2))
    add_textbox(slide, Inches(6.98), Inches(1.65), Inches(5.3), Inches(0.45),
                "风险与治理", size=17, bold=True, color=COLORS["orange"])
    risk_items = [
        "幻觉与事实性：关键输出强制引用源 + 人工复核",
        "数据安全：脱敏、租户隔离、操作审计",
        "合规与版权：提示词与输出策略分级管控",
        "成本失控：缓存、路由小模型、配额与监控",
    ]
    for i, item in enumerate(risk_items):
        add_textbox(slide, Inches(6.98), Inches(2.2) + i * Inches(0.75), Inches(5.3), Inches(0.6),
                    f"⚠ {item}", size=13, color=COLORS["body"])

    set_slide_notes(slide,
        "左右对比结构：左侧价值建立投入信心，右侧风险与治理展示成熟度。强调 AI 落地不是只追效率，更要可控。")

    # ============================================================
    # Slide 8: Closing
    # ============================================================
    slide = prs.slides.add_slide(blank)
    add_slide_bg(slide)
    add_decor_circles(slide)
    add_left_accent(slide)

    add_textbox(slide, Inches(0.95), Inches(2.0), Inches(11.4), Inches(1.2),
                "总结与展望", size=40, bold=True, color=COLORS["title"], align=PP_ALIGN.CENTER)

    closing_bullets = [
        "从「会用大模型」到「建成可运营的智能生产力系统」",
        "场景驱动：先高频痛点，再谈平台",
        "架构先行：数据与治理同步建设",
        "人机协同：Agent + 人工在环闭环",
    ]
    y_start = Inches(3.45)
    for i, b in enumerate(closing_bullets):
        add_textbox(slide, Inches(1.4), y_start + i * Inches(0.55), Inches(10.5), Inches(0.5),
                    f"· {b}", size=16, color=COLORS["body"], align=PP_ALIGN.CENTER)

    add_textbox(slide, Inches(0.95), Inches(6.0), Inches(11.4), Inches(0.6),
                "谢谢 · 欢迎交流讨论", size=20, bold=True, color=COLORS["accent"], align=PP_ALIGN.CENTER)

    # bottom bar
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(6.85), SLIDE_W, Inches(0.65))
    bar.fill.solid()
    bar.fill.fore_color.rgb = COLORS["accent"]
    bar.line.fill.background()
    add_textbox(slide, Inches(0.95), Inches(6.85), Inches(12), Inches(0.65),
                "AI Agent 智能自动化办公系统  ·  自动生成",
                size=12, bold=True, color=COLORS["title"], align=PP_ALIGN.LEFT)

    set_slide_notes(slide,
        "30 秒收束：重复 4 个核心结论，给出下一步行动建议，如‘建议从客服知识库场景启动试点’。")

    # document properties
    prs.core_properties.title = "AI 大模型在企业数字化转型中的应用与实践"
    prs.core_properties.subject = "企业数字化转型 / AI 大模型"
    prs.core_properties.author = "AI Agent 智能自动化办公系统"
    prs.core_properties.keywords = "AI, 大模型, 数字化转型, PPT 模板"

    prs.save(OUTPUT)
    print(f"Saved template to {OUTPUT}")


if __name__ == "__main__":
    create_presentation()
