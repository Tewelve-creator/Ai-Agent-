"""PPT 大纲生成与 .pptx 构建（助手 PptTool 与 PPT Agent 导出共用）。

版式对齐 PPT Agent「科技蓝」预览：深色底、强调色、几何装饰与图标卡，避免白底纯文字。
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from pathlib import Path

logger = logging.getLogger("ppt_service")

# 固定到 backend 目录，避免 uvicorn 工作目录不同导致 generated/ppt_images 读写不一致
_BACKEND_ROOT = Path(__file__).resolve().parents[2]

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from app.services import llm_service, minio_service

try:
    from pptx.oxml import OxmlElement
except ImportError:
    from pptx.oxml.xmlchemy import OxmlElement

# 深色主题幻灯片：主文字纯白，次级浅灰，禁止深棕/深灰低对比色
_ON_DARK_TITLE = RGBColor(0xFF, 0xFF, 0xFF)
_ON_DARK_BODY = RGBColor(0xE8, 0xF0, 0xFA)
_ON_DARK_MUTED = RGBColor(0xCB, 0xD5, 0xE1)

# 主题：背景 + 强调色 + 文字色（深色主题统一高对比白字）
THEMES: dict[str, dict[str, RGBColor]] = {
    "科技蓝": {
        "bg": RGBColor(0x0B, 0x12, 0x20),
        "bg_alt": RGBColor(0x11, 0x1A, 0x2E),
        "card": RGBColor(0x16, 0x22, 0x3A),
        "card_border": RGBColor(0x24, 0x4A, 0x7A),
        "accent": RGBColor(0x36, 0x7B, 0xFE),
        "accent_soft": RGBColor(0x1A, 0x3A, 0x7A),
        "title": _ON_DARK_TITLE,
        "body": _ON_DARK_BODY,
        "muted": _ON_DARK_MUTED,
        "green": RGBColor(0x34, 0xD3, 0x99),
        "orange": RGBColor(0xFB, 0x92, 0x3C),
        "dark": True,
    },
    "流光深空": {
        # 黑底青绿流光 · 高端发布会（原「极简白」）
        "bg": RGBColor(0x00, 0x04, 0x08),
        "bg_alt": RGBColor(0x00, 0x18, 0x20),
        "card": RGBColor(0x0A, 0x28, 0x30),
        "card_border": RGBColor(0x00, 0x8F, 0x7F),
        "accent": RGBColor(0x00, 0xE5, 0xCC),
        "accent_soft": RGBColor(0x10, 0xB9, 0x81),
        "title": _ON_DARK_TITLE,
        "body": RGBColor(0xE2, 0xF8, 0xF5),
        "muted": RGBColor(0x7D, 0xD3, 0xC0),
        "green": RGBColor(0x34, 0xD3, 0x99),
        "orange": RGBColor(0xFB, 0x92, 0x3C),
        "dark": True,
    },
    "商务灰": {
        "bg": RGBColor(0x1E, 0x29, 0x3B),
        "bg_alt": RGBColor(0x27, 0x35, 0x4A),
        "card": RGBColor(0x33, 0x41, 0x55),
        "card_border": RGBColor(0x47, 0x55, 0x69),
        "accent": RGBColor(0x94, 0xA3, 0xB8),
        "accent_soft": RGBColor(0x3F, 0x4F, 0x66),
        "title": _ON_DARK_TITLE,
        "body": _ON_DARK_BODY,
        "muted": _ON_DARK_MUTED,
        "green": RGBColor(0x34, 0xD3, 0x99),
        "orange": RGBColor(0xFB, 0x92, 0x3C),
        "dark": True,
    },
    "专业商务": {
        "bg": RGBColor(0x0F, 0x27, 0x44),
        "bg_alt": RGBColor(0x16, 0x35, 0x58),
        "card": RGBColor(0x1F, 0x4E, 0x79),
        "card_border": RGBColor(0x2E, 0x75, 0xB6),
        "accent": RGBColor(0x2E, 0x75, 0xB6),
        "accent_soft": RGBColor(0x1A, 0x4A, 0x7A),
        "title": _ON_DARK_TITLE,
        "body": _ON_DARK_BODY,
        "muted": _ON_DARK_MUTED,
        "green": RGBColor(0x34, 0xD3, 0x99),
        "orange": RGBColor(0xFB, 0x92, 0x3C),
        "dark": True,
    },
}

# 兼容旧调用
STYLE_COLORS = {k: v["accent"] for k, v in THEMES.items()}

# 助手与 Agent 默认统一主题（除非用户显式选择其他）
DEFAULT_STYLE = "科技蓝"

_STYLE_ALIASES = {
    "极简白": "流光深空",
}

# 统一使用几何矢量标记，禁用 Emoji，避免跨平台字体 fallback 不一致
ICON_CYCLE = ["◆", "●", "■", "▲", "◆", "●", "■", "▲", "◆", "●"]
TOC_ICONS = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10"]


def resolve_style(style: str | None) -> str:
    raw = (style or "").strip()
    raw = _STYLE_ALIASES.get(raw, raw)
    if not raw:
        return DEFAULT_STYLE
    if raw in THEMES:
        return raw
    # 模糊匹配
    for name in THEMES:
        if name in raw or raw in name:
            return name
    return DEFAULT_STYLE


def _extract_json(text: str) -> dict:
    text = text.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            raise ValueError("LLM 未返回有效 JSON 结果")
        data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("LLM 返回结构异常（非对象）")
    return data


def _clean_text(text: str) -> str:
    """移除常见 markdown 标记、多余空白与特殊项目符号。"""
    if not text:
        return ""
    # 去掉 markdown 加粗、斜体、行内代码、链接文本
    cleaned = re.sub(r"\*\*?|\`+|__?|\[|\]\([^)]+\)", "", str(text))
    # 去掉常见列表符号与多余空白
    cleaned = re.sub(r"^[\s]*[-•·*#>]+\s*", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\n+", "\n", cleaned)
    return cleaned.strip()


def _slide_body(raw: dict) -> str:
    """提取详细正文：优先 body，其次足够长的 content（避免把短要点当正文）。

    单页容量有限（预览/放映 16:9），正文过长会被裁切或缩到难读，因此硬限制在 220 字。
    """
    body = _clean_text(str(raw.get("body") or ""))
    if len(body) >= 40:
        return body[:220]
    content = _clean_text(str(raw.get("content") or ""))
    if len(content) >= 40:
        return content[:220]
    return ""


def _split_long_body_slides(slides: list[dict], max_body_len: int = 220) -> list[dict]:
    """把 body 超过单页容量的幻灯片按段落拆成多页，避免一页塞满小字。"""
    out: list[dict] = []
    for raw in slides:
        body = str(raw.get("body") or raw.get("content") or "").strip()
        bullets = _slide_bullets(raw) if isinstance(raw, dict) else []
        if len(body) <= max_body_len:
            out.append(raw)
            continue
        # 按段落或句号拆分
        chunks = re.split(r"\n{2,}|(?<=[。！？])", body)
        chunks = [c.strip() for c in chunks if c.strip()]
        if not chunks:
            out.append(raw)
            continue
        # 尽量合并小段落到接近 max_body_len
        groups: list[str] = []
        cur = ""
        for chunk in chunks:
            if cur and len(cur) + len(chunk) > max_body_len:
                groups.append(cur)
                cur = chunk
            else:
                cur = f"{cur}\n\n{chunk}" if cur else chunk
        if cur:
            groups.append(cur)
        for i, group in enumerate(groups):
            item = dict(raw)
            item["body"] = group.strip()
            item["content"] = group.strip()
            if i > 0:
                item["title"] = f"{raw.get('title') or '内容'}（续）"
                item["bullets"] = bullets[:1] or ["继续说明"]
            else:
                item["bullets"] = bullets
            out.append(item)
    return out


def _normalize_slides(slides: list, pages: int, title: str) -> list[dict]:
    """统一为 {title, bullets[], content, notes?, image?}，content 为详细长文（可为空）。"""
    out: list[dict] = []
    for i, raw in enumerate(slides):
        if not isinstance(raw, dict):
            continue
        st = str(raw.get("title") or f"第 {i + 1} 页").strip() or f"第 {i + 1} 页"
        bullets = _slide_bullets(raw)
        body = _slide_body(raw)
        item = {"page": i + 1, "title": st, "bullets": bullets, "content": body}
        chart = raw.get("chart")
        if isinstance(chart, dict) and chart.get("categories") and chart.get("series"):
            item["chart"] = chart
        layout = str(raw.get("layout") or "").strip()
        if layout:
            item["layout"] = layout
        notes = str(raw.get("notes") or "").strip()
        if notes:
            item["notes"] = notes[:2000]
        image = raw.get("image")
        if isinstance(image, dict) and (image.get("filename") or image.get("url") or image.get("path")):
            item["image"] = {
                "filename": str(image.get("filename") or ""),
                "url": str(image.get("url") or ""),
                "keyword": str(image.get("keyword") or ""),
                "source": str(image.get("source") or ""),
                "path": str(image.get("path") or ""),
                "category": str(image.get("category") or ""),
                "provider": str(image.get("provider") or ""),
                "attribution": str(image.get("attribution") or ""),
                "search_query": str(image.get("search_query") or ""),
                "remote_url": str(image.get("remote_url") or ""),
                "landing": str(image.get("landing") or ""),
            }
        out.append(item)
    if not out:
        out = _fallback_slides(title, pages)
    if len(out) > pages:
        out = out[:pages]
    while len(out) < pages:
        n = len(out) + 1
        out.append(
            {
                "page": n,
                "title": f"补充要点 {n}",
                "bullets": [f"{title} — 补充说明 {n}"],
                "content": "",
            }
        )
    for i, s in enumerate(out):
        s["page"] = i + 1
        s["layout"] = str(s.get("layout") or "").strip() or _layout_for_slide(
            {**s, "body": s.get("content") or ""}, i, len(out)
        )
    return out


def _slide_bullets(slide: dict) -> list[str]:
    def _cap(text: str, limit: int = 28) -> str:
        t = text.strip()
        if len(t) <= limit:
            return t
        cut = limit
        for sep in ("，", "、", "；", "：", ",", " "):
            idx = t.rfind(sep, 8, limit)
            if idx > 0:
                cut = idx
                break
        return t[:cut].rstrip("，、；：, ") + "…"

    bullets = slide.get("bullets")
    if isinstance(bullets, list) and bullets:
        cleaned = [_clean_text(str(b)).strip() for b in bullets if _clean_text(str(b)).strip()]
        if cleaned:
            return [_cap(b) for b in cleaned[:5]]
    # 无 bullets 时：若 content/body 是长文，只抽前几句作要点，避免把整段拆成一堆短句
    content = str(slide.get("body") or slide.get("content") or "").strip()
    if not content:
        return ["（待补充要点）"]
    parts = re.split(r"[\n；;]+|(?<=[。！？])", content)
    parts = [p.strip(" -\t•·") for p in parts if p and p.strip(" -\t•·")]
    if len(content) >= 40:
        short = [_cap(p) for p in parts[:4] if p]
        return short or [_cap(content)]
    if len(parts) >= 2:
        return [_cap(p) for p in parts[:5]]
    return [_cap(content)]


def build_outline_from_reference(title: str, pages: int, reference_text: str) -> dict:
    """从 Excel 洞察等参考资料规则生成多页大纲（不依赖 LLM）。"""
    bullets: list[str] = []
    for raw in reference_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("汇报任务") or line.startswith("分析要点"):
            continue
        if line.startswith("- "):
            line = line[2:].strip()
        if line:
            bullets.append(line[:80])

    if not bullets:
        return {
            "title": title,
            "subtitle": "基于 Excel 数据分析",
            "slides": _fallback_slides(title, pages),
        }

    slides: list[dict] = [
        {"page": 1, "title": title, "bullets": ["数据驱动业务汇报", "基于 Excel Agent 智能分析"]},
        {
            "page": 2,
            "title": "目录",
            "bullets": ["数据概览", "核心指标", "维度分析", "趋势洞察", "业务建议", "总结展望"][: max(3, pages - 2)],
        },
    ]

    # 概览页：规模类描述
    overview = [b for b in bullets if "行" in b and "列" in b][:2]
    if overview:
        slides.append({"page": 3, "title": "数据概览", "bullets": overview[:4]})

    # 指标页
    metrics = [b for b in bullets if "关键指标" in b][:4]
    if metrics:
        slides.append({"page": len(slides) + 1, "title": "核心指标", "bullets": metrics})

    # 维度汇总页
    dimensions = [b for b in bullets if b.startswith("按「")][:3]
    if dimensions:
        slides.append({"page": len(slides) + 1, "title": "维度分析", "bullets": dimensions})

    # 趋势与其他
    others = [
        b
        for b in bullets
        if b not in overview and b not in metrics and b not in dimensions
    ][:6]
    if others:
        slides.append({"page": len(slides) + 1, "title": "趋势与发现", "bullets": others[:5]})

    slides.append(
        {
            "page": len(slides) + 1,
            "title": "总结与建议",
            "bullets": [
                "持续关注高贡献区域与品类",
                "优化成本结构，提升利润率",
                "加强数据质量治理，降低缺失值影响",
            ],
        }
    )

    return {
        "title": title,
        "subtitle": "基于 Excel 数据分析",
        "slides": _normalize_slides(slides, pages, title),
    }


async def generate_outline(
    title: str,
    pages: int,
    style: str,
    reference_text: str = "",
    detail_level: str = "detailed",
) -> dict:
    style = resolve_style(style)
    detailed = (detail_level or "detailed").strip().lower() != "brief"
    if detailed:
        detail_rules = (
            "3. 内容页（非封面/目录/结尾）必须同时给出 bullets 与 body：\n"
            "   - bullets：3～5 条核心要点，每条不超过 22 字，一句一事，禁止过长复合句；\n"
            "   - body：详细论述正文，80～160 字完整段落；必须保证投影可读，禁止超过 180 字。\n"
            "4. 封面/目录/结尾页 body 可为空字符串；不要 markdown 符号。\n"
            "5. 版式要适合 16:9 预览与全屏放映，文字必须完整可见，不要把信息堆进单页。\n"
        )
        struct = (
            '{"title":"PPT总标题","subtitle":"副标题","slides":['
            '{"page":1,"title":"封面标题","bullets":["汇报人/日期"],"body":""},'
            '{"page":2,"title":"目录","bullets":["章节1","章节2"],"body":""},'
            '{"page":3,"title":"要点页","bullets":["要点1","要点2"],'
            '"body":"本页详细论述段落……"}]}'
        )
    else:
        detail_rules = (
            "3. 每页 bullets 3～5 条，每条不超过 22 字，信息密度适中，适合投影阅读。\n"
            "4. body 一律输出空字符串；不要 markdown 符号。\n"
            "5. 版式要适合 16:9 预览与全屏放映，文字必须完整可见。\n"
        )
        struct = (
            '{"title":"PPT总标题","subtitle":"副标题","slides":['
            '{"page":1,"title":"封面标题","bullets":["汇报人/日期"],"body":""},'
            '{"page":2,"title":"目录","bullets":["章节1","章节2"],"body":""},'
            '{"page":3,"title":"要点页","bullets":["要点1","要点2","要点3"],"body":""}]}'
        )
    system = (
        "你是PPT Agent，负责生成可直接做演示的PPT文稿结构。只输出JSON，禁止Markdown/代码块/解释。\n"
        "要求：\n"
        f"1. 结构：{struct}\n"
        f"2. slides 数量必须等于 {pages}，page 从 1 连续编号；第1页为封面（title 用正式主题名，不要只写「封面」），第2页尽量为目录。\n"
        f"{detail_rules}"
        "6. 有参考资料时优先提炼参考资料中的事实与结构，不要编造无法核验的数据。\n"
        f"7. 文案调性贴近「{style}」商务演示风格。\n"
        "直接输出JSON。"
    )
    mode = "详细长文" if detailed else "精简要点"
    prompt = f"PPT主题：{title}\n总页数：{pages}页\n演示风格：{style}\n内容模式：{mode}"
    if reference_text:
        prompt += f"\n参考资料文本：\n{reference_text[:8000]}"

    raw: str | None = None
    ppt_exc: Exception | None = None
    try:
        raw = await llm_service.chat_json_ppt(prompt, system=system)
    except Exception as exc:
        ppt_exc = exc
        logger.warning("PPT 专用模型大纲失败: %s", exc)
        if llm_service.llm_configured():
            try:
                raw = await llm_service.chat_json(prompt, system=system)
                logger.info("PPT 大纲已回退到全局 LLM_MODEL")
            except Exception as main_exc:
                logger.warning("全局 LLM 大纲也失败: %s", main_exc)
                raise ppt_exc from main_exc
        else:
            raise

    data = _extract_json(raw)
    slides = data.get("slides") or []
    if not isinstance(slides, list):
        slides = []
    slides = _split_long_body_slides(slides)
    data["slides"] = _normalize_slides(slides, pages, title)
    data.setdefault("title", title)
    data.setdefault("subtitle", "AI Agent 智能自动化办公系统")
    data["detail_level"] = "detailed" if detailed else "brief"
    return data


async def generate_speaker_notes(
    *,
    deck_title: str,
    page: int,
    total: int,
    slide_title: str,
    bullets: list[str] | None = None,
    content: str = "",
    style: str = "科技蓝",
) -> str:
    """为单页生成演讲备注（口语化、可直接上台讲）。"""
    style = resolve_style(style)
    bullets = [str(b).strip() for b in (bullets or []) if str(b).strip()][:8]
    body = (content or "").strip()[:500]
    system = (
        "你是 PPT 演讲教练。根据单页幻灯片内容，写一段可直接上台使用的演讲备注。\n"
        "要求：\n"
        "1. 只输出备注正文，禁止 Markdown、禁止标题、禁止 JSON。\n"
        "2. 80～180 字，口语化，先结论后展开，最后给一句过渡/行动建议。\n"
        "3. 不要复读标题，不要写「大家好」「谢谢大家」等套话（除非是封面/结尾页）。\n"
        f"4. 文案调性贴近「{style}」。"
    )
    prompt = (
        f"演示主题：{deck_title or '演示文稿'}\n"
        f"当前页：第 {max(1, page)} / {max(1, total)} 页\n"
        f"本页标题：{slide_title or '未命名'}\n"
        f"本页要点：{'；'.join(bullets) if bullets else '（无）'}\n"
        f"本页正文：{body or '（无）'}\n"
        "请生成本页演讲备注："
    )
    try:
        raw = await llm_service.chat_text_ppt(prompt, system=system)
        notes = _clean_text(str(raw or "")).strip()
        notes = re.sub(r"^```(?:\w+)?|```$", "", notes, flags=re.M).strip()
        if notes:
            return notes[:500]
    except Exception as exc:
        logger.warning("generate_speaker_notes failed: %s", exc)

    # 兜底模板（不依赖 LLM）
    tip = bullets[0] if bullets else (slide_title or "本页重点")
    return (
        f"针对「{slide_title or '本页'}」：先点出核心结论——{tip}；"
        f"再用 1～2 个要点展开；最后用一句话衔接下页。"
    )[:500]


def _fallback_slides(title: str, pages: int) -> list[dict]:
    slides = [
        {"page": 1, "title": title, "bullets": ["AI Agent 智能自动化办公系统", "汇报演示"]},
        {
            "page": 2,
            "title": "目录",
            "bullets": [f"第{i}部分" for i in range(1, max(3, pages - 1))],
        },
    ]
    for i in range(1, max(1, pages - 1)):
        slides.append(
            {
                "page": i + 2,
                "title": f"要点 {i}",
                "bullets": [f"{title} — 关键内容 {i}.{j}" for j in range(1, 4)],
            }
        )
    return _normalize_slides(slides, pages, title)


def _set_run_font(run, *, size: Pt, bold: bool, color: RGBColor, name: str = "Microsoft YaHei") -> None:
    run.font.size = size
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = name
    # 同时设置 East Asian 字体，确保中文在 Windows / WPS / macOS 下正常显示
    try:
        rPr = run._r.get_or_add_rPr()
        ea = rPr.find(qn("a:ea"))
        if ea is None:
            ea = OxmlElement("a:ea")
            rPr.append(ea)
        ea.set("typeface", name)
    except Exception:
        pass


def _add_shape(slide, shape_type, left, top, width, height, fill: RGBColor, line: bool = False):
    shape = slide.shapes.add_shape(shape_type, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    if line:
        shape.line.color.rgb = fill
    else:
        shape.line.fill.background()
    return shape


def _add_rounded_card(slide, left, top, width, height, fill: RGBColor, line: RGBColor | None = None):
    """添加圆角矩形卡片并置于底层；可选描边。"""
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    if line:
        shape.line.color.rgb = line
        shape.line.width = Pt(1)
    else:
        shape.line.fill.background()
    _send_to_back(slide, shape)
    return shape


def _send_to_back(slide, shape) -> None:
    spTree = slide.shapes._spTree
    sp = shape._element
    spTree.remove(sp)
    spTree.insert(2, sp)


def _add_bg(slide, prs: Presentation, color: RGBColor) -> None:
    shape = _add_shape(slide, MSO_SHAPE.RECTANGLE, Emu(0), Emu(0), prs.slide_width, prs.slide_height, color)
    _send_to_back(slide, shape)


def _estimate_fit(text: str, width_in: float, height_in: float, font_pt: float) -> bool:
    """按中文字符估算文本是否能放进给定宽高（行高取 1.35 倍字号）。"""
    if not text or width_in <= 0 or height_in <= 0:
        return True
    chars_per_line = max(1, int(width_in * 72 / (font_pt * 0.65)))
    line_height_in = font_pt * 1.35 / 72
    lines_needed = (len(text) + chars_per_line - 1) // chars_per_line
    return lines_needed * line_height_in <= height_in


def _fit_font_size(
    text: str,
    width_in: float,
    height_in: float,
    max_pt: float = 26,
    min_pt: float = 12,
) -> float:
    """在限制框内找到能容纳文本的最大字号，每次降 1pt。"""
    if not text or width_in <= 0 or height_in <= 0:
        return max_pt
    for pt in range(int(max_pt), int(min_pt) - 1, -1):
        if _estimate_fit(text, width_in, height_in, float(pt)):
            return float(pt)
    return float(min_pt)


def _fit_text(
    text: str,
    width_in: float,
    height_in: float,
    max_pt: float = 26,
    min_pt: float = 12,
) -> tuple[float, str]:
    """返回适合的字号，以及必要时截断加省略号的文本。"""
    pt = _fit_font_size(text, width_in, height_in, max_pt, min_pt)
    chars_per_line = max(1, int(width_in * 72 / (pt * 0.65)))
    max_lines = max(1, int(height_in / (pt * 1.35 / 72)))
    max_chars = chars_per_line * max_lines
    if len(text) > max_chars:
        return pt, text[: max_chars - 1] + "…"
    return pt, text


def _add_textbox(
    slide,
    left,
    top,
    width,
    height,
    text: str,
    *,
    size: Pt,
    color: RGBColor,
    bold: bool = False,
    align=PP_ALIGN.LEFT,
    font_name: str = "Microsoft YaHei",
    anchor=MSO_ANCHOR.TOP,
    auto_fit: bool = False,
    min_size: Pt = Pt(10),
) -> None:
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    tf.auto_size = None
    tf.word_wrap = True
    try:
        tf.paragraphs[0].alignment = align
    except Exception:
        pass
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    display_text = text
    display_size = size
    if auto_fit and hasattr(width, "inches") and hasattr(height, "inches"):
        display_size, display_text = _fit_text(
            text, width.inches, height.inches, max_pt=size.pt, min_pt=min_size.pt
        )
    run.text = display_text
    # auto_fit 返回 float（pt），size 本身是 Length 对象；统一转成 Pt 长度
    if hasattr(display_size, "pt"):
        font_size = Pt(display_size.pt)
    else:
        font_size = Pt(display_size)
    _set_run_font(run, size=font_size, bold=bold, color=color, name=font_name)
    try:
        tf.auto_size = None
        shape = box
        shape.text_frame.auto_size = None
    except Exception:
        pass
    return box


def _icon_for(index: int, title: str = "") -> str:
    """统一返回几何标记，保持视觉一致；具体含义通过卡片标题表达。"""
    return ICON_CYCLE[index % len(ICON_CYCLE)]


def _decorate_cover(slide, prs: Presentation, theme: dict) -> None:
    """封面几何装饰：右上大圆 + 底部色带，贴近 PPT Agent 预览气质。"""
    # 右上装饰圆
    c1 = _add_shape(
        slide,
        MSO_SHAPE.OVAL,
        Inches(9.2),
        Inches(-1.2),
        Inches(5.5),
        Inches(5.5),
        theme["accent_soft"],
    )
    _send_to_back(slide, c1)
    c2 = _add_shape(
        slide,
        MSO_SHAPE.OVAL,
        Inches(10.8),
        Inches(4.2),
        Inches(3.2),
        Inches(3.2),
        theme["accent"],
    )
    _send_to_back(slide, c2)
    # 底部强调带
    _add_shape(
        slide,
        MSO_SHAPE.RECTANGLE,
        Emu(0),
        Inches(6.85),
        prs.slide_width,
        Inches(0.65),
        theme["accent"],
    )
    # 左侧竖条
    _add_shape(
        slide,
        MSO_SHAPE.RECTANGLE,
        Inches(0),
        Inches(0),
        Inches(0.22),
        prs.slide_height,
        theme["accent"],
    )


def _decorate_content(slide, prs: Presentation, theme: dict) -> None:
    """内容页：左侧强调条 + 标题下方短装饰线（对齐标杆模板）。"""
    _add_shape(
        slide,
        MSO_SHAPE.RECTANGLE,
        Inches(0),
        Inches(0),
        Inches(0.22),
        prs.slide_height,
        theme["accent"],
    )
    # 标题下方短装饰线
    _add_shape(
        slide,
        MSO_SHAPE.RECTANGLE,
        Inches(0.85),
        Inches(1.35),
        Inches(3.2),
        Inches(0.06),
        theme["accent"],
    )


def _add_icon_badge(slide, left, top, icon: str, theme: dict, size: float = 0.7) -> None:
    """标题左侧菱形/圆点图标，使用主题色块 + 几何标记。"""
    badge = _add_shape(
        slide,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        Inches(left),
        Inches(top),
        Inches(size),
        Inches(size),
        theme["accent"],
    )
    try:
        badge.adjustments[0] = 0.25
    except Exception:
        pass
    _add_textbox(
        slide,
        Inches(left),
        Inches(top + 0.05),
        Inches(size),
        Inches(size - 0.1),
        icon,
        size=Pt(20),
        color=theme["title"],
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def _render_cover(slide, prs, theme, stitle: str, subtitle: str, bullets: list[str]) -> None:
    _add_bg(slide, prs, theme["bg"])
    _decorate_cover(slide, prs, theme)

    _add_textbox(
        slide,
        Inches(0.95),
        Inches(1.15),
        Inches(8.5),
        Inches(0.4),
        "AI AGENT OFFICE",
        size=Pt(13),
        color=theme["muted"],
        bold=True,
    )
    # 主题名：若大纲写「封面」则用总标题语义已在调用方处理
    _add_textbox(
        slide,
        Inches(0.95),
        Inches(2.0),
        Inches(10.5),
        Inches(1.6),
        stitle,
        size=Pt(36),
        color=theme["title"],
        bold=True,
    )
    _add_textbox(
        slide,
        Inches(0.95),
        Inches(3.85),
        Inches(10.0),
        Inches(0.7),
        subtitle,
        size=Pt(18),
        color=theme["body"],
    )
    meta = "  ·  ".join(bullets[:3]) if bullets else "AI Agent 智能自动化办公系统"
    _add_textbox(
        slide,
        Inches(0.95),
        Inches(5.2),
        Inches(10.0),
        Inches(0.45),
        meta,
        size=Pt(14),
        color=theme["muted"],
    )
    _add_textbox(
        slide,
        Inches(0.95),
        Inches(6.95),
        Inches(10.0),
        Inches(0.4),
        "AI Agent 智能自动化办公系统  ·  自动生成",
        size=Pt(12),
        color=theme["title"],
        bold=True,
    )


def _render_toc(slide, prs, theme, stitle: str, bullets: list[str]) -> None:
    """目录页：双列卡片，编号 + 标题 + 副标题，对齐标杆模板。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_content(slide, prs, theme)
    _add_textbox(
        slide,
        Inches(0.9),
        Inches(0.45),
        Inches(10),
        Inches(0.7),
        stitle or "目录 CONTENTS",
        size=Pt(30),
        color=theme["title"],
        bold=True,
        align=PP_ALIGN.LEFT,
    )
    items = bullets[:8] or ["章节一", "章节二", "章节三", "章节四"]
    card_w = 5.85
    card_h = 1.05
    start_x = [0.75, 6.73]
    start_y = 1.55
    gap_y = 1.15
    for i, item in enumerate(items):
        col = i % 2
        row = i // 2
        x = start_x[col]
        y = start_y + row * gap_y
        card = _add_shape(
            slide,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            Inches(x),
            Inches(y),
            Inches(card_w),
            Inches(card_h),
            theme["card"],
        )
        card.line.color.rgb = theme.get("card_border", theme["accent_soft"])
        card.line.width = Pt(1)
        _send_to_back(slide, card)
        # 编号
        _add_textbox(
            slide,
            Inches(x + 0.22),
            Inches(y + 0.22),
            Inches(0.58),
            Inches(0.58),
            TOC_ICONS[i % len(TOC_ICONS)],
            size=Pt(15),
            color=theme["accent"],
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        # 拆分标题与副标题（按第一个 "：" 或 " - "）
        title_text = item
        sub_text = ""
        for sep in ("：", " - ", " — ", ": "):
            if sep in item:
                title_text, sub_text = item.split(sep, 1)
                break
        _add_textbox(
            slide,
            Inches(x + 0.95),
            Inches(y + 0.15),
            Inches(card_w - 1.2),
            Inches(0.35),
            title_text,
            size=Pt(16),
            color=theme["title"],
            bold=True,
        )
        if sub_text:
            _add_textbox(
                slide,
                Inches(x + 0.95),
                Inches(y + 0.52),
                Inches(card_w - 1.2),
                Inches(0.35),
                sub_text,
                size=Pt(12),
                color=theme["muted"],
            )


def _split_bullet(bullet: str) -> tuple[str, str]:
    """把单条 bullet 拆成标题与描述（按中文冒号/英文冒号/横杠）。"""
    for sep in ("：", " - ", " — ", ": ", "–", ":"):
        if sep in bullet:
            title, desc = bullet.split(sep, 1)
            return title.strip(), desc.strip()
    return bullet.strip(), ""


def _render_content(
    slide,
    prs,
    theme,
    stitle: str,
    bullets: list[str],
    index: int,
    body: str = "",
    image_path: str | Path | None = None,
) -> None:
    """默认内容页：有正文时左侧指标卡 + 右侧正文卡；无正文时按数量自动选择 2×2 卡片或列表。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_content(slide, prs, theme)
    icon = _icon_for(index, stitle)
    _add_icon_badge(slide, 0.85, 0.4, icon, theme, size=0.7)

    has_image = bool(image_path and Path(image_path).is_file())
    _add_textbox(
        slide,
        Inches(1.75),
        Inches(0.48),
        Inches(10.5),
        Inches(0.7),
        stitle,
        size=Pt(26),
        color=theme["title"],
        bold=True,
    )

    body = (body or "").strip()

    if body:
        items = bullets[:5] if bullets else ["核心要点"]
        card_h = min(1.05, 5.0 / max(len(items), 1))
        for i, bullet in enumerate(items):
            title_b, desc = _split_bullet(bullet)
            y = 1.55 + i * (card_h + 0.10)
            _add_rounded_card(slide, Inches(0.75), Inches(y), Inches(6.0), Inches(card_h), theme["card"], theme.get("card_border"))
            _add_shape(slide, MSO_SHAPE.OVAL, Inches(0.98), Inches(y + 0.08), Inches(0.35), Inches(0.35), theme["accent"])
            _add_textbox(
                slide,
                Inches(0.98),
                Inches(y + 0.08),
                Inches(0.35),
                Inches(0.35),
                "●",
                size=Pt(11),
                color=theme["title"],
                bold=True,
                align=PP_ALIGN.CENTER,
            )
            _add_textbox(
                slide,
                Inches(1.45),
                Inches(y + 0.08),
                Inches(5.0),
                Inches(0.32),
                title_b,
                size=Pt(14),
                color=theme["title"],
                bold=True,
            )
            if desc:
                _add_textbox(
                    slide,
                    Inches(1.45),
                    Inches(y + 0.44),
                    Inches(5.0),
                    Inches(0.45),
                    desc,
                    size=Pt(12),
                    color=theme["muted"],
                )
        _add_rounded_card(slide, Inches(7.0), Inches(1.55), Inches(5.5), Inches(5.2), theme["card"], theme.get("card_border"))
        _add_textbox(
            slide,
            Inches(7.25),
            Inches(1.75),
            Inches(5.0),
            Inches(4.8),
            body[:900],
            size=Pt(13),
            color=theme["body"],
        )
    elif has_image:
        items = bullets[:6] if bullets else ["（待补充要点）"]
        for i, bullet in enumerate(items):
            y = 1.55 + i * 0.82
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.85), Inches(y), Inches(0.42), Inches(0.42), theme["accent"])
            _add_textbox(
                slide,
                Inches(0.95),
                Inches(y + 0.02),
                Inches(0.42),
                Inches(0.4),
                "●",
                size=Pt(11),
                color=theme["title"],
                bold=True,
                align=PP_ALIGN.CENTER,
            )
            _add_textbox(
                slide,
                Inches(1.4),
                Inches(y),
                Inches(5.2),
                Inches(0.62),
                bullet,
                size=Pt(14),
                color=theme["body"],
            )
        try:
            slide.shapes.add_picture(str(image_path), Inches(7.0), Inches(1.55), width=Inches(5.5))
        except Exception:
            pass
    elif len(bullets) <= 4 and bullets:
        card_w, card_h = 5.85, 2.2
        starts_x = [0.75, 6.73]
        start_y = 1.45
        gap_y = 2.35
        accent_colors = [theme["accent"], theme.get("green", theme["accent"]), theme.get("orange", theme["accent"]), theme["accent"]]
        for i, bullet in enumerate(bullets[:4]):
            col = i % 2
            row = i // 2
            x = starts_x[col]
            y = start_y + row * gap_y
            title_b, desc = _split_bullet(bullet)
            _add_rounded_card(slide, Inches(x), Inches(y), Inches(card_w), Inches(card_h), theme["card"], theme.get("card_border"))
            _add_shape(slide, MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(card_w), Inches(0.08), accent_colors[i % len(accent_colors)])
            _add_textbox(
                slide,
                Inches(x + 0.22),
                Inches(y + 0.28),
                Inches(card_w - 0.44),
                Inches(0.45),
                title_b,
                size=Pt(18),
                color=theme["title"],
                bold=True,
            )
            if desc:
                _add_textbox(
                    slide,
                    Inches(x + 0.22),
                    Inches(y + 0.82),
                    Inches(card_w - 0.44),
                    Inches(1.2),
                    desc,
                    size=Pt(13),
                    color=theme["body"],
                )
    else:
        items = bullets[:8] if bullets else ["（待补充要点）"]
        cols = 2 if len(items) > 4 and not has_image else 1
        rows = (len(items) + cols - 1) // cols
        col_w = (11.6 - 0.3 * (cols - 1)) / cols
        for i, bullet in enumerate(items):
            col = i // rows
            row = i % rows
            left = 0.85 + col * (col_w + 0.3)
            top = 1.55 + row * 0.78
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(0.42), Inches(0.42), theme["accent"])
            _add_textbox(
                slide,
                Inches(left + 0.05),
                Inches(top + 0.02),
                Inches(0.42),
                Inches(0.4),
                "●",
                size=Pt(11),
                color=theme["title"],
                bold=True,
                align=PP_ALIGN.CENTER,
            )
            _add_textbox(
                slide,
                Inches(left + 0.55),
                Inches(top),
                Inches(col_w - 0.65),
                Inches(0.62),
                bullet,
                size=Pt(15),
                color=theme["body"],
            )



def _render_card_grid(slide, prs, theme, stitle: str, bullets: list[str]) -> None:
    """2×2 卡片网格：适用于核心应用场景、多维度等 2-4 条要点。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_content(slide, prs, theme)
    icon = _icon_for(0, stitle)
    _add_icon_badge(slide, 0.85, 0.4, icon, theme, size=0.7)
    _add_textbox(
        slide,
        Inches(1.75),
        Inches(0.48),
        Inches(10.5),
        Inches(0.7),
        stitle,
        size=Pt(26),
        color=theme["title"],
        bold=True,
    )
    items = bullets[:4] or ["要点一", "要点二", "要点三", "要点四"]
    card_w, card_h = 5.85, 2.2
    starts_x = [0.75, 6.73]
    start_y = 1.45
    gap_y = 2.35
    accent_colors = [theme["accent"], theme.get("green", theme["accent"]), theme.get("orange", theme["accent"]), theme["accent"]]
    for i, bullet in enumerate(items):
        col = i % 2
        row = i // 2
        x = starts_x[col]
        y = start_y + row * gap_y
        title_b, desc = _split_bullet(bullet)
        _add_rounded_card(slide, Inches(x), Inches(y), Inches(card_w), Inches(card_h), theme["card"], theme.get("card_border"))
        _add_shape(slide, MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(card_w), Inches(0.08), accent_colors[i % len(accent_colors)])
        _add_textbox(
            slide,
            Inches(x + 0.22),
            Inches(y + 0.28),
            Inches(card_w - 0.44),
            Inches(0.45),
            title_b,
            size=Pt(18),
            color=theme["title"],
            bold=True,
        )
        if desc:
            _add_textbox(
                slide,
                Inches(x + 0.22),
                Inches(y + 0.82),
                Inches(card_w - 0.44),
                Inches(1.2),
                desc,
                size=Pt(13),
                color=theme["body"],
            )


def _render_layers(slide, prs, theme, stitle: str, bullets: list[str]) -> None:
    """三层架构瀑布图：适用于技术架构、分层体系。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_content(slide, prs, theme)
    icon = _icon_for(0, stitle)
    _add_icon_badge(slide, 0.85, 0.4, icon, theme, size=0.7)
    _add_textbox(
        slide,
        Inches(1.75),
        Inches(0.48),
        Inches(10.5),
        Inches(0.7),
        stitle,
        size=Pt(26),
        color=theme["title"],
        bold=True,
    )
    items = bullets[:5] or ["数据层", "模型层", "应用层"]
    colors = [theme.get("orange", theme["accent"]), theme["accent"], theme.get("green", theme["accent"]), theme["accent"], theme.get("green", theme["accent"])]
    block_h = 1.35
    gap = 1.75
    start_y = 1.5
    for i, bullet in enumerate(items):
        y = start_y + i * gap
        title_b, desc = _split_bullet(bullet)
        color = colors[i % len(colors)]
        block = _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.2), Inches(y), Inches(10.9), Inches(block_h), theme["card"])
        block.line.color.rgb = color
        block.line.width = Pt(2)
        if i < len(items) - 1:
            _add_shape(slide, MSO_SHAPE.DOWN_ARROW, Inches(6.35), Inches(y + block_h), Inches(0.6), Inches(0.45), color)
        _add_textbox(
            slide,
            Inches(1.5),
            Inches(y + 0.15),
            Inches(2.5),
            Inches(0.5),
            title_b,
            size=Pt(18),
            color=color,
            bold=True,
        )
        _add_textbox(
            slide,
            Inches(1.5),
            Inches(y + 0.62),
            Inches(10.3),
            Inches(0.6),
            desc,
            size=Pt(13),
            color=theme["body"],
        )


def _render_timeline(slide, prs, theme, stitle: str, bullets: list[str]) -> None:
    """水平时间线：适用于实施步骤、阶段方法。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_content(slide, prs, theme)
    icon = _icon_for(0, stitle)
    _add_icon_badge(slide, 0.85, 0.4, icon, theme, size=0.7)
    _add_textbox(
        slide,
        Inches(1.75),
        Inches(0.48),
        Inches(10.5),
        Inches(0.7),
        stitle,
        size=Pt(26),
        color=theme["title"],
        bold=True,
    )
    items = bullets[:5] or ["步骤一", "步骤二", "步骤三", "步骤四"]
    colors = [theme["accent"], theme.get("green", theme["accent"]), theme.get("orange", theme["accent"]), theme["accent"], theme.get("green", theme["accent"])]
    line_y = 3.0
    _add_shape(slide, MSO_SHAPE.RECTANGLE, Inches(1.0), Inches(line_y), Inches(11.3), Inches(0.04), theme.get("card_border", theme["accent_soft"]))
    step_gap = 11.3 / len(items)
    for i, bullet in enumerate(items):
        title_b, desc = _split_bullet(bullet)
        color = colors[i % len(colors)]
        x = 1.0 + i * step_gap + step_gap / 2 - 0.75
        _add_shape(slide, MSO_SHAPE.OVAL, Inches(x), Inches(line_y - 0.18), Inches(0.4), Inches(0.4), color)
        _add_textbox(
            slide,
            Inches(x),
            Inches(line_y - 0.18),
            Inches(0.4),
            Inches(0.4),
            f"{i + 1:02d}",
            size=Pt(10),
            color=theme["title"],
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _add_textbox(
            slide,
            Inches(x - 0.6),
            Inches(line_y + 0.35),
            Inches(2.7),
            Inches(0.4),
            title_b,
            size=Pt(15),
            color=theme["title"],
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _add_textbox(
            slide,
            Inches(x - 0.6),
            Inches(line_y + 0.82),
            Inches(2.7),
            Inches(1.3),
            desc,
            size=Pt(11),
            color=theme["muted"],
            align=PP_ALIGN.CENTER,
        )
    if len(bullets) > len(items):
        rest = bullets[len(items):]
        principle = "  ·  ".join(rest)
        _add_rounded_card(slide, Inches(0.75), Inches(5.4), Inches(11.8), Inches(1.4), theme["card"], theme.get("card_border"))
        _add_textbox(
            slide,
            Inches(1.0),
            Inches(5.55),
            Inches(11.3),
            Inches(0.35),
            "关键原则",
            size=Pt(14),
            color=theme["accent"],
            bold=True,
        )
        _add_textbox(
            slide,
            Inches(1.0),
            Inches(5.92),
            Inches(11.3),
            Inches(0.75),
            principle,
            size=Pt(13),
            color=theme["body"],
        )
def _parse_kpi_bullet(bullet: str) -> tuple[str, str, str]:
    """解析 KPI 要点：兼容「3×｜标题｜说明」与「3× 标题：说明」。"""
    raw = str(bullet or "").strip()
    if not raw:
        return "—", "指标", ""
    parts = [p.strip() for p in re.split(r"[｜|]", raw) if p.strip()]
    if len(parts) >= 2:
        return parts[0][:10], parts[1][:20], " ".join(parts[2:])[:40]
    m = re.match(r"^([^\s]{1,8})\s+(.+)$", raw)
    if m:
        title_b, desc = _split_bullet(m.group(2))
        return m.group(1)[:10], title_b[:20], desc[:40]
    title_b, desc = _split_bullet(raw)
    return (title_b[:6] or "—"), title_b[:20], desc[:40]


def _render_kpi_trend(slide, prs, theme, stitle: str, bullets: list[str], body: str = "") -> None:
    """指标卡 + 下方进展列表：对齐前端 kpi-trend 预览。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_content(slide, prs, theme)
    icon = _icon_for(0, stitle)
    _add_icon_badge(slide, 0.85, 0.4, icon, theme, size=0.7)
    _add_textbox(
        slide,
        Inches(1.75),
        Inches(0.48),
        Inches(10.5),
        Inches(0.7),
        stitle,
        size=Pt(26),
        color=theme["title"],
        bold=True,
    )
    if body:
        _add_textbox(
            slide,
            Inches(0.85),
            Inches(1.15),
            Inches(11.5),
            Inches(0.4),
            body[:80],
            size=Pt(13),
            color=theme["muted"],
        )

    items = bullets[:4] or ["—｜指标一｜待补充", "—｜指标二｜待补充", "—｜指标三｜待补充", "—｜指标四｜待补充"]
    card_w = 2.85
    gap = 0.2
    start_x = 0.75
    y = 1.7 if body else 1.45
    accent_colors = [
        theme["accent"],
        theme.get("green", theme["accent"]),
        theme.get("orange", theme["accent"]),
        theme["accent"],
    ]
    for i, bullet in enumerate(items):
        value, title_b, desc = _parse_kpi_bullet(bullet)
        x = start_x + i * (card_w + gap)
        color = accent_colors[i % len(accent_colors)]
        _add_rounded_card(slide, Inches(x), Inches(y), Inches(card_w), Inches(1.85), theme["card"], theme.get("card_border"))
        _add_shape(slide, MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(card_w), Inches(0.08), color)
        _add_textbox(
            slide,
            Inches(x + 0.15),
            Inches(y + 0.28),
            Inches(card_w - 0.3),
            Inches(0.5),
            value,
            size=Pt(22),
            color=color,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _add_textbox(
            slide,
            Inches(x + 0.15),
            Inches(y + 0.85),
            Inches(card_w - 0.3),
            Inches(0.35),
            title_b,
            size=Pt(13),
            color=theme["title"],
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _add_textbox(
            slide,
            Inches(x + 0.15),
            Inches(y + 1.25),
            Inches(card_w - 0.3),
            Inches(0.45),
            desc or " ",
            size=Pt(11),
            color=theme["muted"],
            align=PP_ALIGN.CENTER,
        )

    rest = bullets[4:8]
    if rest:
        list_y = y + 2.1
        for i, bullet in enumerate(rest):
            title_b, desc = _split_bullet(bullet)
            row_y = list_y + i * 0.7
            _add_rounded_card(
                slide,
                Inches(0.75),
                Inches(row_y),
                Inches(11.8),
                Inches(0.6),
                theme["card"],
                theme.get("card_border"),
            )
            _add_shape(
                slide,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                Inches(0.95),
                Inches(row_y + 0.12),
                Inches(0.55),
                Inches(0.36),
                theme["accent"],
            )
            _add_textbox(
                slide,
                Inches(0.95),
                Inches(row_y + 0.12),
                Inches(0.55),
                Inches(0.36),
                f"{i + 1:02d}",
                size=Pt(11),
                color=theme["title"],
                bold=True,
                align=PP_ALIGN.CENTER,
            )
            _add_textbox(
                slide,
                Inches(1.7),
                Inches(row_y + 0.08),
                Inches(10.5),
                Inches(0.28),
                title_b,
                size=Pt(14),
                color=theme["title"],
                bold=True,
            )
            if desc:
                _add_textbox(
                    slide,
                    Inches(1.7),
                    Inches(row_y + 0.32),
                    Inches(10.5),
                    Inches(0.24),
                    desc,
                    size=Pt(11),
                    color=theme["muted"],
                )


def _render_closing(slide, prs, theme, stitle: str, bullets: list[str]) -> None:
    """总结页：居中标题 + 4-5 条核心结论 + 致谢，对齐标杆模板。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_cover(slide, prs, theme)
    _add_textbox(
        slide,
        Inches(0.95),
        Inches(2.0),
        Inches(11.4),
        Inches(1.2),
        stitle or "总结与展望",
        size=Pt(40),
        color=theme["title"],
        bold=True,
        align=PP_ALIGN.CENTER,
    )

    items = bullets if bullets else ["感谢聆听"]
    y_start = 3.45
    for i, b in enumerate(items[:5]):
        _add_textbox(
            slide,
            Inches(1.4),
            Inches(y_start + i * 0.55),
            Inches(10.5),
            Inches(0.5),
            f"· {b}",
            size=Pt(16),
            color=theme["body"],
            align=PP_ALIGN.CENTER,
        )

    _add_textbox(
        slide,
        Inches(0.95),
        Inches(6.0),
        Inches(11.4),
        Inches(0.6),
        "谢谢 · 欢迎交流讨论",
        size=Pt(20),
        color=theme["accent"],
        bold=True,
        align=PP_ALIGN.CENTER,
    )

def _is_toc(title: str, index: int) -> bool:
    """通过标题关键词判断目录页，不再强制第 2 页为目录。"""
    return any(k in (title or "") for k in ("目录", "议程", "大纲", "Contents", "Table of"))


def _is_closing(title: str, index: int, total: int) -> bool:
    """通过标题关键词判断结尾/总结页，不再强制最后一页为结尾。"""
    return any(k in (title or "") for k in ("总结", "展望", "谢谢", "Q&A", "致谢", "结语", "Conclusion"))


def _is_comparison(title: str) -> bool:
    return any(k in (title or "") for k in ("对比", "比较", "优劣", "差异", "方案对比", "竞品"))


def _is_chart(title: str, body: str = "") -> bool:
    src = f"{title or ''} {body or ''}"
    return any(k in src for k in ("数据", "统计", "趋势", "增长", "图表", "占比", "销量", "营收", "用户量", "渗透率"))


def _has_real_chart_data(slide: dict | None) -> bool:
    """是否具备可导出的真实图表数据（禁止用假数列冒充业务图）。"""
    if not isinstance(slide, dict):
        return False
    chart = slide.get("chart")
    if not isinstance(chart, dict):
        return False
    cats = chart.get("categories")
    series = chart.get("series")
    return bool(cats) and isinstance(series, list) and len(series) > 0


def _is_card_grid(title: str, bullets: list[str]) -> bool:
    return len(bullets) <= 4 and any(k in title for k in ("场景", "应用", "领域", "方向", "维度", "案例"))


def _is_layers(title: str, bullets: list[str]) -> bool:
    if any(k in title for k in ("架构", "分层", "体系", "框架", "层级")):
        return True
    return any("层" in b for b in bullets[:5])


def _is_timeline(title: str, bullets: list[str]) -> bool:
    if any(k in title for k in ("步骤", "流程", "落地", "实施", "方法", "路径", "阶段", "计划")):
        return True
    return any(re.match(r"^(\d{2}|\d)[\.、\s]", b) for b in bullets[:5])


def _layout_for_slide(slide: dict, index: int, total: int) -> str:
    """返回幻灯片版式：cover / toc / card-grid / layers / timeline / comparison / chart / kpi-trend / closing / content。"""
    title = slide.get("title") or ""
    body = slide.get("body") or slide.get("content") or ""
    bullets = slide.get("bullets") or []
    explicit = str(slide.get("layout") or "").strip()
    if explicit:
        mapping = {
            "content": "content",
            "card-grid": "card-grid",
            "layers": "layers",
            "timeline": "timeline",
            "comparison": "comparison",
            "chart": "chart",
            "kpi-trend": "kpi-trend",
            "summary": "summary",
            "closing": "closing",
            "toc": "toc",
            "cover": "cover",
        }
        if explicit in mapping:
            # 显式 chart 但无真实数据时降级，避免导出假数列
            if explicit == "chart" and not _has_real_chart_data(slide):
                return "content"
            return mapping[explicit]
    if index == 0:
        return "cover"
    if _is_toc(title, index):
        return "toc"
    if _is_closing(title, index, total):
        return "closing"
    if _is_comparison(title):
        return "comparison"
    # 仅当有真实 chart 数据时才用图表版式；标题含「数据」不等于可画图
    if _is_chart(title, body) and _has_real_chart_data(slide):
        return "chart"
    if _is_card_grid(title, bullets):
        return "card-grid"
    if _is_layers(title, bullets):
        return "layers"
    if _is_timeline(title, bullets):
        return "timeline"
    return "content"


def _render_comparison(slide, prs, theme, stitle: str, bullets: list[str]) -> None:
    """左右对比版式：按「价值/风险」关键词自动分组，绿色 vs 橙色卡片。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_content(slide, prs, theme)
    icon = _icon_for(0, stitle)
    _add_icon_badge(slide, 0.85, 0.4, icon, theme, size=0.7)
    _add_textbox(
        slide,
        Inches(1.75),
        Inches(0.48),
        Inches(10.5),
        Inches(0.7),
        stitle,
        size=Pt(26),
        color=theme["title"],
        bold=True,
    )

    left_items: list[str] = []
    right_items: list[str] = []
    rest: list[str] = []
    for b in bullets:
        if any(k in b for k in ("价值", "效率", "质量", "体验", "创新", "优势", "收益", "成效")):
            left_items.append(b)
        elif any(k in b for k in ("风险", "治理", "安全", "合规", "成本", "问题", "挑战", "劣势", "缺陷")):
            right_items.append(b)
        else:
            rest.append(b)
    while rest:
        if len(left_items) <= len(right_items):
            left_items.append(rest.pop(0))
        else:
            right_items.append(rest.pop(0))
    if not left_items:
        left_items = ["（待补充）"]
    if not right_items:
        right_items = ["（待补充）"]

    def _render_side(label: str, items: list[str], accent: RGBColor, dot: str, x: float) -> None:
        _add_rounded_card(slide, Inches(x), Inches(1.45), Inches(5.85), Inches(5.2), theme["card"], theme.get("card_border"))
        _add_textbox(
            slide,
            Inches(x + 0.25),
            Inches(1.65),
            Inches(5.3),
            Inches(0.45),
            label,
            size=Pt(17),
            color=accent,
            bold=True,
        )
        for i, item in enumerate(items[:6]):
            title_b, desc = _split_bullet(item)
            y = 2.2 + i * 0.75
            _add_textbox(
                slide,
                Inches(x + 0.25),
                Inches(y),
                Inches(5.3),
                Inches(0.6),
                f"{dot} {title_b}",
                size=Pt(13),
                color=theme["body"],
            )
            if desc:
                _add_textbox(
                    slide,
                    Inches(x + 0.45),
                    Inches(y + 0.28),
                    Inches(5.1),
                    Inches(0.35),
                    desc,
                    size=Pt(11),
                    color=theme["muted"],
                )

    _render_side("价值指标", left_items, theme.get("green", theme["accent"]), "✓", 0.75)
    _render_side("风险与治理", right_items, theme.get("orange", theme["accent"]), "!", 6.73)

def _render_chart(
    slide,
    prs,
    theme,
    stitle: str,
    bullets: list[str],
    chart_data_dict: dict | None = None,
    body: str = "",
) -> None:
    """数据图版式：左侧指标卡 + 右侧原生图表；优先使用 slide['chart'] 数据。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_content(slide, prs, theme)
    icon = _icon_for(0, stitle)
    _add_icon_badge(slide, 0.85, 0.4, icon, theme, size=0.7)
    _add_textbox(
        slide,
        Inches(1.75),
        Inches(0.48),
        Inches(10.5),
        Inches(0.7),
        stitle,
        size=Pt(26),
        color=theme["title"],
        bold=True,
    )

    chart_kind = ""
    chart_data = CategoryChartData()
    if chart_data_dict and chart_data_dict.get("categories") and chart_data_dict.get("series"):
        categories = chart_data_dict["categories"]
        series_list = chart_data_dict["series"]
        chart_kind = str(chart_data_dict.get("kind") or "").strip().lower()
        chart_data.categories = tuple(categories)
        for s in series_list:
            name = s.get("name", "数据")
            values = s.get("values", [])
            chart_data.add_series(str(name), tuple(values))
    else:
        # 无真实数据时不绘制假图表（调用方应已降级为 content；此处兜底为空柱）
        logger.warning("chart layout without real data; skip fabricating series")
        chart_data.categories = ("—",)
        chart_data.add_series("（无数据）", (0,))
        chart_kind = "bar"

    if chart_kind == "line":
        xl_type = XL_CHART_TYPE.LINE_MARKERS
    elif chart_kind == "pie":
        xl_type = XL_CHART_TYPE.PIE
    elif chart_kind == "radar":
        xl_type = XL_CHART_TYPE.RADAR_MARKERS
    else:
        xl_type = XL_CHART_TYPE.COLUMN_CLUSTERED

    chart = slide.shapes.add_chart(
        xl_type, Inches(7.0), Inches(1.55), Inches(5.5), Inches(4.6), chart_data
    ).chart
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.BOTTOM
    if chart_kind != "pie":
        for axis in (chart.category_axis, chart.value_axis):
            axis.tick_labels.font.size = Pt(11)
            try:
                axis.tick_labels.font.color.rgb = theme["body"]
            except Exception:
                pass
    if chart.has_title and chart_data_dict and chart_data_dict.get("title"):
        chart.chart_title.text_frame.text = str(chart_data_dict["title"])
        chart.chart_title.text_frame.paragraphs[0].font.size = Pt(13)
        chart.chart_title.text_frame.paragraphs[0].font.color.rgb = theme["title"]

    items = bullets[:4] if bullets else ["（请补充数据洞察）"]
    for i, bullet in enumerate(items):
        title_b, desc = _split_bullet(bullet)
        y = 1.55 + i * 1.15
        _add_rounded_card(slide, Inches(0.75), Inches(y), Inches(6.0), Inches(1.0), theme["card"], theme.get("card_border"))
        _add_shape(slide, MSO_SHAPE.OVAL, Inches(0.98), Inches(y + 0.08), Inches(0.35), Inches(0.35), theme["accent"])
        _add_textbox(
            slide,
            Inches(0.98),
            Inches(y + 0.08),
            Inches(0.35),
            Inches(0.35),
            "●",
            size=Pt(11),
            color=theme["title"],
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _add_textbox(
            slide,
            Inches(1.45),
            Inches(y + 0.08),
            Inches(5.0),
            Inches(0.32),
            title_b,
            size=Pt(14),
            color=theme["title"],
            bold=True,
        )
        if desc:
            _add_textbox(
                slide,
                Inches(1.45),
                Inches(y + 0.44),
                Inches(5.0),
                Inches(0.45),
                desc,
                size=Pt(12),
                color=theme["muted"],
            )

def _render_summary(slide, prs, theme, stitle: str, bullets: list[str]) -> None:
    """总结页版式：3 列核心结论卡片。"""
    _add_bg(slide, prs, theme["bg"])
    _decorate_content(slide, prs, theme)
    _add_textbox(
        slide,
        Inches(1.0),
        Inches(0.55),
        Inches(11.3),
        Inches(0.8),
        stitle,
        size=Pt(30),
        color=theme["title"],
        bold=True,
        align=PP_ALIGN.CENTER,
        auto_fit=True,
        min_size=Pt(22),
    )
    items = bullets[:3] if bullets else ["结论一", "结论二", "结论三"]
    card_w = 3.4
    gap = 0.45
    start_x = (13.333 - (card_w * 3 + gap * 2)) / 2
    for i, item in enumerate(items):
        x = start_x + i * (card_w + gap)
        _add_shape(
            slide,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            Inches(x),
            Inches(2.1),
            Inches(card_w),
            Inches(3.8),
            theme["card"],
        )
        _add_textbox(
            slide,
            Inches(x + 0.25),
            Inches(2.35),
            Inches(card_w - 0.5),
            Inches(0.6),
            f"0{i + 1}",
            size=Pt(36),
            color=theme["accent"],
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _add_textbox(
            slide,
            Inches(x + 0.25),
            Inches(3.15),
            Inches(card_w - 0.5),
            Inches(2.55),
            item,
            size=Pt(16),
            color=theme["body"],
            align=PP_ALIGN.CENTER,
            auto_fit=True,
            min_size=Pt(12),
        )


def build_ppt_from_outline(outline: dict, style: str = "科技蓝") -> tuple[Path, list[str]]:
    """按 PPT Agent 常规主题方案构建 pptx（深色主题底、图标卡、几何装饰）。

    返回 (文件路径, 警告列表)；警告多为备注写入失败等非致命问题。
    """
    output_dir = Path("generated")
    output_dir.mkdir(parents=True, exist_ok=True)
    file_id = str(uuid.uuid4())[:8]
    output = output_dir / f"ppt_{file_id}.pptx"

    style = resolve_style(style)
    theme = THEMES[style]
    title = outline.get("title") or "演示文稿"
    subtitle = outline.get("subtitle") or "AI Agent 智能自动化办公系统"
    raw_slides = outline.get("slides") or []
    if not isinstance(raw_slides, list):
        raw_slides = []
    pages = max(len(raw_slides), 1)
    slides = _normalize_slides(raw_slides, pages, title)
    notes_warnings: list[str] = []

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]  # 空白版式，禁止用标题占位符（否则会变白底）

    for index, slide_data in enumerate(slides):
        slide = prs.slides.add_slide(blank)
        stitle = slide_data.get("title") or f"第 {index + 1} 页"
        bullets = _slide_bullets(slide_data)
        body = str(slide_data.get("content") or slide_data.get("body") or "").strip()

        # 封面标题若仅为「封面」，改用总主题，避免空洞
        if index == 0 and stitle.strip() in {"封面", "封面页", "Title", "Cover"}:
            stitle = title

        layout = _layout_for_slide(slide_data, index, len(slides))
        if index == 0 or layout == "cover":
            _render_cover(slide, prs, theme, stitle, subtitle, bullets)
        elif layout == "toc":
            _render_toc(slide, prs, theme, stitle, bullets)
        elif layout == "card-grid":
            _render_card_grid(slide, prs, theme, stitle, bullets)
        elif layout == "layers":
            _render_layers(slide, prs, theme, stitle, bullets)
        elif layout == "timeline":
            _render_timeline(slide, prs, theme, stitle, bullets)
        elif layout == "kpi-trend":
            _render_kpi_trend(slide, prs, theme, stitle, bullets, body=body)
        elif layout == "comparison":
            _render_comparison(slide, prs, theme, stitle, bullets)
        elif layout == "chart":
            chart_dict = slide_data.get("chart") if isinstance(slide_data.get("chart"), dict) else None
            if _has_real_chart_data(slide_data):
                _render_chart(
                    slide, prs, theme, stitle, bullets, chart_data_dict=chart_dict, body=body
                )
            else:
                image_meta = slide_data.get("image") if isinstance(slide_data.get("image"), dict) else {}
                image_path = _resolve_slide_image_path(image_meta)
                _render_content(
                    slide, prs, theme, stitle, bullets, index, body=body, image_path=image_path
                )
        elif layout == "summary":
            _render_summary(slide, prs, theme, stitle, bullets)
        elif layout == "closing":
            _render_closing(slide, prs, theme, stitle, bullets)
        else:
            image_meta = slide_data.get("image") if isinstance(slide_data.get("image"), dict) else {}
            image_path = _resolve_slide_image_path(image_meta)
            _render_content(
                slide, prs, theme, stitle, bullets, index, body=body, image_path=image_path
            )

        # 演讲备注写入 pptx notes（有内容才写）
        notes_text = str(slide_data.get("notes") or "").strip()
        if notes_text:
            try:
                notes_slide = slide.notes_slide
                frame = notes_slide.notes_text_frame
                if frame is None:
                    raise RuntimeError("notes_text_frame missing")
                frame.text = notes_text[:2000]
            except Exception:
                notes_warnings.append(f"第 {index + 1} 页备注未写入")

    prs.core_properties.title = str(outline.get("title") or title)
    prs.core_properties.subject = str(outline.get("subtitle") or subtitle)[:255]
    prs.core_properties.author = "AI Agent 智能自动化办公系统"
    prs.core_properties.keywords = "AI, 大模型, 数字化转型, PPT"

    prs.save(output)
    return output, notes_warnings


def _illustrations_dir() -> Path:
    d = _BACKEND_ROOT / "generated" / "ppt_images"
    d.mkdir(parents=True, exist_ok=True)
    return d


def read_ppt_image_bytes(filename: str) -> bytes | None:
    """读取配图二进制：本地 generated → MinIO 回退。"""
    safe = Path(filename).name
    if not safe or safe != filename:
        return None
    local = _illustrations_dir() / safe
    if local.is_file():
        return local.read_bytes()
    object_key = f"ppt/images/{safe}"
    try:
        return minio_service.download_bytes(object_key)
    except Exception:
        return None


# 联网配图：国内/弱网下单源常 >10s，需总预算 + 快速本地兜底
_IMAGE_HTTP_TIMEOUT = None  # lazy: httpx.Timeout(5.0, connect=2.0)
_WEB_ILLUST_BUDGET_SEC = 10.0
_MAX_IMAGE_DOWNLOAD_TRIES = 2
_OG_PAGE_FETCH_LIMIT = 2


def _image_http_timeout():
    import httpx

    global _IMAGE_HTTP_TIMEOUT
    if _IMAGE_HTTP_TIMEOUT is None:
        _IMAGE_HTTP_TIMEOUT = httpx.Timeout(5.0, connect=2.0)
    return _IMAGE_HTTP_TIMEOUT


def _resolve_slide_image_path(image_meta: dict | None) -> Path | None:
    if not image_meta:
        return None
    raw_path = str(image_meta.get("path") or "").strip()
    if raw_path:
        p = Path(raw_path)
        if p.is_file():
            return p
    filename = str(image_meta.get("filename") or "").strip()
    if filename:
        # 仅允许 generated/ppt_images 下文件名，防路径穿越
        safe = Path(filename).name
        p = _illustrations_dir() / safe
        if p.is_file():
            return p
    return None


# 分类：标题命中权重大，避免全文共享词（如「数据/AI」）把所有页压成同一类
_SLIDE_IMAGE_CATEGORIES: list[tuple[tuple[str, ...], str, str]] = [
    (("工地", "施工", "建筑", "基建", "工程", "塔吊"), "construction site building", "工程建设"),
    (("监控", "摄像", "传感", "巡检", "视觉"), "surveillance monitoring sensors camera", "监控传感"),
    (("物联网", "iot", "边缘", "设备联网", "智能硬件"), "IoT smart devices network", "物联设备"),
    (("背景", "趋势", "行业", "现状"), "industry trends", "趋势洞察"),
    (("架构", "技术", "系统", "平台", "云", "路径"), "cloud architecture diagram", "技术架构"),
    (("安全", "风险", "合规", "治理", "头盔"), "cybersecurity safety construction", "安全治理"),
    (("流程", "审批", "办公", "自动化", "落地", "实施"), "workflow automation", "流程落地"),
    (("知识", "文档", "检索", "rag", "问答"), "knowledge base search", "知识检索"),
    (("数据", "分析", "统计", "图表", "指标", "看板"), "analytics dashboard charts", "数据分析"),
    (("客户", "服务", "营销", "增长", "场景"), "customer service growth", "业务场景"),
    (("团队", "协同", "协作", "组织"), "team collaboration", "团队协同"),
    (("价值", "评估", "效益", "roi"), "business value metrics", "价值评估"),
    (("总结", "展望", "未来", "下一步"), "future roadmap", "总结展望"),
    (("ai", "智能", "模型", "agent", "大模型"), "artificial intelligence neural network", "智能能力"),
]

# 中文主题词 → 英文配图检索词（长词优先匹配）
_IMAGE_QUERY_TRANSLATIONS: dict[str, str] = {
    "智慧工地": "smart construction site",
    "工地监控": "construction site monitoring",
    "监控系统": "monitoring surveillance system",
    "智慧农业": "smart agriculture farming",
    "智慧城市": "smart city urban",
    "数字孪生": "digital twin",
    "企业知识库": "enterprise knowledge base",
    "技术架构": "technical architecture",
    "混合检索": "hybrid search",
    "性能优化": "performance optimization",
    "最佳实践": "best practices",
    "实践案例": "case study",
    "工地": "construction site",
    "施工": "construction work",
    "建筑": "building architecture",
    "基建": "infrastructure construction",
    "工程": "engineering project",
    "监控": "monitoring surveillance",
    "摄像": "security camera",
    "传感": "IoT sensors",
    "巡检": "inspection patrol",
    "物联网": "internet of things IoT",
    "边缘": "edge computing",
    "平台": "platform technology",
    "数据": "data analytics",
    "分析": "data analysis",
    "安全": "safety security",
    "头盔": "safety helmet",
    "塔吊": "tower crane",
    "智能": "smart intelligent",
    "自动化": "automation",
    "办公": "office workplace",
    "协同": "collaboration teamwork",
    "营销": "marketing business",
    "客户": "customer service",
    "增长": "business growth",
    "医疗": "healthcare medical",
    "教育": "education learning",
    "金融": "finance banking",
    "制造": "manufacturing factory",
    "能源": "energy power",
    "环保": "environment sustainability",
    "物流": "logistics supply chain",
    "零售": "retail commerce",
    "农业": "agriculture farming",
    "交通": "transportation traffic",
    "云": "cloud computing",
    "模型": "AI model machine learning",
    "大模型": "large language model AI",
}


def _text_to_image_search_en(text: str, *, max_terms: int = 8) -> str:
    """从中文/英文混合文本提取英文配图检索词。"""
    import re

    raw = (text or "").strip()
    if not raw:
        return ""
    terms: list[str] = []
    seen: set[str] = set()
    for zh, en in sorted(_IMAGE_QUERY_TRANSLATIONS.items(), key=lambda x: -len(x[0])):
        if zh in raw and en not in seen:
            terms.append(en)
            seen.add(en)
    for token in re.findall(r"[A-Za-z][A-Za-z0-9+._-]{1,}", raw):
        low = token.lower()
        if low not in seen and len(low) >= 2:
            terms.append(token)
            seen.add(low)
    return " ".join(terms[:max_terms]).strip()


def _score_image_category(
    title: str,
    bullets: list[str] | None,
    content: str = "",
    *,
    deck_title: str = "",
) -> tuple[str, str, str]:
    """按整份主题 + 本页标题优先打分，返回 (英文视觉主题, 中文标签, 分类 id)。"""
    deck_l = (deck_title or "").lower()
    title_l = (title or "").lower()
    bullet_snip = " ".join((bullets or [])[:4])[:180].lower()
    content_snip = (content or "")[:120].lower()
    context = f"{deck_l} {title_l} {bullet_snip} {content_snip}"
    best_key = "business"
    best_en = "modern business technology"
    best_zh = "商务科技"
    best_score = 0
    for keys, en, zh in _SLIDE_IMAGE_CATEGORIES:
        score = 0
        for k in keys:
            kl = k.lower()
            if kl in deck_l:
                score += 4
            if kl in title_l:
                score += 6
            if kl in bullet_snip:
                score += 2
            if kl in content_snip:
                score += 1
        if score > best_score:
            best_score = score
            best_en, best_zh, best_key = en, zh, zh
    if best_score == 0 and deck_title:
        deck_en = _text_to_image_search_en(deck_title, max_terms=4)
        if deck_en:
            best_en = deck_en
            best_zh = deck_title[:12] or "主题相关"
            best_key = best_zh
    return best_en, best_zh, best_key


def _prompt_for_slide(
    title: str,
    bullets: list[str] | None = None,
    content: str = "",
    *,
    deck_title: str = "",
    index: int = 0,
    style: str = "科技蓝",
) -> dict[str, str | int | list[str]]:
    """为每一页构造检索词：整份 PPT 主题 + 本页标题/要点/正文，联网检索相关公开配图。"""
    import hashlib

    en_theme, zh_label, category = _score_image_category(
        title, bullets, content, deck_title=deck_title
    )
    tip = ""
    if bullets:
        tip = str(bullets[0]).strip()[:48]
    elif content:
        tip = str(content).strip().replace("\n", " ")[:48]

    slide_blob = " ".join(
        filter(None, [title, tip, " ".join((bullets or [])[:3]), (content or "")[:80]])
    )
    deck_en = _text_to_image_search_en(deck_title, max_terms=5)
    slide_en = _text_to_image_search_en(slide_blob, max_terms=6)

    # 英文检索：演示主题 + 本页内容 + 版式分类（Wikimedia / Openverse / DDG）
    primary_parts = [p for p in (deck_en, slide_en, en_theme) if p]
    search_query = " ".join(dict.fromkeys(" ".join(primary_parts).split()))[:120]
    if not search_query:
        search_query = en_theme

    alt_queries: list[str] = []
    if deck_en and slide_en:
        alt_queries.append(f"{deck_en} {slide_en}"[:120])
    if deck_en:
        alt_queries.append(f"{deck_en} {en_theme}"[:120])
    if slide_en:
        alt_queries.append(slide_en[:100])
    alt_queries.append(en_theme)

    # 中文检索：整份主题 + 本页标题/要点（DuckDuckGo 图搜对中文更友好）
    web_query = " ".join(filter(None, [deck_title, title, tip, " ".join((bullets or [])[:2])]))[:120]
    if not web_query.strip():
        web_query = search_query

    search_queries = list(
        dict.fromkeys(q for q in [search_query, web_query, *alt_queries] if q and str(q).strip())
    )

    seed_src = f"{index}|{deck_title}|{title}|{search_query}|{tip}"
    seed = int(hashlib.md5(seed_src.encode("utf-8")).hexdigest()[:8], 16)
    label = f"{zh_label} · {title}".strip(" ·")[:40]
    keyword = (
        f"{deck_title[:16]} · {label}"[:52]
        if deck_title and deck_title not in title
        else label
    )
    return {
        "search_query": search_query,
        "search_queries": search_queries,
        "keyword": keyword,
        "category": category,
        "en_theme": en_theme,
        "seed": seed,
        "tip": tip,
        "web_query": web_query,
        "relevance_text": " ".join(filter(None, [deck_title, title, slide_blob]))[:240],
    }


# 优先采用的公开/官方图源域名（开放许可或机构站）
_PREFERRED_IMAGE_HOSTS = (
    "upload.wikimedia.org",
    "commons.wikimedia.org",
    "wikipedia.org",
    "openverse.org",
    "wordpress.org",
    "flickr.com",
    "staticflickr.com",
    "nasa.gov",
    "esa.int",
    "nih.gov",
    "noaa.gov",
    "europa.eu",
    "unsplash.com",
    "images.unsplash.com",
    "pexels.com",
    "images.pexels.com",
    "rawpixel.com",
    "nappy.co",
    "burst.shopify.com",
)


def _host_score(url: str) -> int:
    from urllib.parse import urlparse

    try:
        host = (urlparse(url).netloc or "").lower()
    except Exception:
        return 0
    for i, pref in enumerate(_PREFERRED_IMAGE_HOSTS):
        if pref in host:
            return 100 - i
    if host.endswith(".gov") or host.endswith(".edu") or host.endswith(".mil"):
        return 50
    return 5


async def _search_openverse_images(query: str, *, page_size: int = 8) -> list[dict]:
    """Openverse：聚合 Wikimedia / 博物馆 / CC 等公开图源（短超时，失败即跳过）。"""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=_image_http_timeout(), follow_redirects=True) as client:
            resp = await client.get(
                "https://api.openverse.org/v1/images/",
                params={
                    "q": query[:120],
                    "page_size": min(page_size, 20),
                    "license_type": "commercial,modification",
                    "aspect_ratio": "wide,tall,square",
                    "size": "large,medium",
                },
                headers={"User-Agent": "AIOfficePPT/1.0 (demo; educational)"},
            )
            if resp.status_code != 200:
                return []
            data = resp.json()
            results = data.get("results") or []
            out: list[dict] = []
            for item in results:
                url = str(item.get("url") or item.get("thumbnail") or "").strip()
                if not url.startswith("http"):
                    continue
                out.append(
                    {
                        "url": url,
                        "title": str(item.get("title") or "")[:80],
                        "source": str(item.get("source") or "openverse"),
                        "foreign_landing_url": str(item.get("foreign_landing_url") or ""),
                        "provider": "openverse",
                    }
                )
            return out
    except Exception:
        return []


async def _search_wikimedia_images(query: str, *, limit: int = 6) -> list[dict]:
    """Wikimedia Commons 官方 API。"""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=_image_http_timeout(), follow_redirects=True) as client:
            resp = await client.get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "format": "json",
                    "generator": "search",
                    "gsrnamespace": 6,
                    "gsrlimit": limit,
                    "gsrsearch": query[:100],
                    "prop": "imageinfo",
                    "iiprop": "url|mime|size",
                    "iiurlwidth": 960,
                },
                headers={"User-Agent": "AIOfficePPT/1.0 (demo; educational)"},
            )
            if resp.status_code != 200:
                return []
            pages = ((resp.json() or {}).get("query") or {}).get("pages") or {}
            out: list[dict] = []
            for page in pages.values():
                infos = page.get("imageinfo") or []
                if not infos:
                    continue
                info = infos[0]
                mime = str(info.get("mime") or "")
                if not mime.startswith("image/"):
                    continue
                url = str(info.get("thumburl") or info.get("url") or "").strip()
                if not url.startswith("http"):
                    continue
                out.append(
                    {
                        "url": url,
                        "title": str(page.get("title") or "")[:80],
                        "source": "wikimedia",
                        "foreign_landing_url": str(info.get("descriptionurl") or ""),
                        "provider": "wikimedia",
                    }
                )
            return out
    except Exception:
        return []


_DDG_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


async def _search_ddg_images(query: str, *, limit: int = 8) -> list[dict]:
    """DuckDuckGo 图片检索（联网公开结果）。"""
    import re
    from urllib.parse import quote_plus

    import httpx

    try:
        async with httpx.AsyncClient(timeout=_image_http_timeout(), follow_redirects=True, headers={"User-Agent": _DDG_UA}) as client:
            landing = await client.get(f"https://duckduckgo.com/?q={quote_plus(query)}&iax=images&ia=images")
            text = landing.text or ""
            m = re.search(r"[\"']vqd[\"']\s*:\s*[\"']([^\"']+)[\"']", text)
            if not m:
                m = re.search(r"vqd=([\d-]+)", text)
            if not m:
                return []
            vqd = m.group(1)
            resp = await client.get(
                "https://duckduckgo.com/i.js",
                params={
                    "l": "us-en",
                    "o": "json",
                    "q": query,
                    "vqd": vqd,
                    "f": ",,,",
                    "p": "1",
                },
                headers={"Referer": "https://duckduckgo.com/"},
            )
            if resp.status_code != 200:
                return []
            rows = (resp.json() or {}).get("results") or []
            out: list[dict] = []
            for row in rows[:limit]:
                url = str(row.get("image") or row.get("thumbnail") or "").strip()
                if not url.startswith("http"):
                    continue
                out.append(
                    {
                        "url": url,
                        "title": str(row.get("title") or "")[:80],
                        "source": str(row.get("source") or "duckduckgo"),
                        "foreign_landing_url": str(row.get("url") or ""),
                        "provider": "duckduckgo",
                    }
                )
            return out
    except Exception:
        return []


async def _search_official_og_images(query: str, *, limit: int = 4) -> list[dict]:
    """联网搜索网页，从官方/机构站点抽取 og:image 作为引用图。"""
    import re
    from urllib.parse import quote_plus, urljoin, urlparse

    import httpx

    out: list[dict] = []
    try:
        async with httpx.AsyncClient(timeout=_image_http_timeout(), follow_redirects=True, headers={"User-Agent": _DDG_UA}) as client:
            # 偏向机构/百科类结果
            q = f"{query} (site:wikipedia.org OR site:gov OR site:edu OR site:ibm.com OR site:microsoft.com OR site:google.com OR site:aws.amazon.com)"
            html = (await client.get(f"https://html.duckduckgo.com/html/?q={quote_plus(q)}")).text
            links = re.findall(r'class="result__a"[^>]*href="([^"]+)"', html)
            if not links:
                links = re.findall(r'uddg=([^&"]+)', html)
                from urllib.parse import unquote

                links = [unquote(x) for x in links]
            cleaned: list[str] = []
            for href in links:
                if href.startswith("//"):
                    href = "https:" + href
                if "duckduckgo.com" in href and "uddg=" in href:
                    from urllib.parse import parse_qs, unquote, urlparse as _up

                    qs = parse_qs(_up(href).query)
                    uddg = qs.get("uddg", [""])[0]
                    href = unquote(uddg) if uddg else href
                if href.startswith("http") and "duckduckgo.com" not in href:
                    cleaned.append(href)
            for page_url in cleaned[:_OG_PAGE_FETCH_LIMIT]:
                if len(out) >= limit:
                    break
                try:
                    page = await client.get(page_url)
                    if page.status_code >= 400:
                        continue
                    body = page.text or ""
                    m = re.search(
                        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
                        body,
                        re.I,
                    )
                    if not m:
                        m = re.search(
                            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
                            body,
                            re.I,
                        )
                    if not m:
                        continue
                    img_url = m.group(1).strip()
                    if img_url.startswith("//"):
                        img_url = "https:" + img_url
                    elif img_url.startswith("/"):
                        img_url = urljoin(page_url, img_url)
                    if not img_url.startswith("http"):
                        continue
                    host = urlparse(page_url).netloc
                    out.append(
                        {
                            "url": img_url,
                            "title": host,
                            "source": host,
                            "foreign_landing_url": page_url,
                            "provider": "official",
                        }
                    )
                except Exception:
                    continue
    except Exception:
        return out
    return out


async def _search_web_images(query: str, *, web_query: str = "") -> list[dict]:
    """联网检索：Wikimedia → DuckDuckGo 图搜 → 官方页 og:image（Openverse 作补充）。"""
    import asyncio

    async def _inner() -> list[dict]:
        primary = await asyncio.gather(
            _search_wikimedia_images(query),
            _search_ddg_images(query),
            _search_official_og_images(web_query or query),
            return_exceptions=True,
        )
        merged: list[dict] = []
        seen: set[str] = set()
        for part in primary:
            if isinstance(part, Exception) or not part:
                continue
            for item in part:
                url = item.get("url") or ""
                if not url or url in seen:
                    continue
                seen.add(url)
                merged.append(item)
        if len(merged) < 3:
            try:
                extra = await _search_openverse_images(query)
                for item in extra:
                    url = item.get("url") or ""
                    if not url or url in seen:
                        continue
                    seen.add(url)
                    merged.append(item)
            except Exception:
                pass

        def _rank(item: dict) -> int:
            provider = str(item.get("provider") or "")
            base = _host_score(str(item.get("url") or ""))
            if provider == "official":
                return base + 40
            if provider == "wikimedia":
                return base + 30
            if provider == "openverse":
                return base + 20
            return base

        merged.sort(key=_rank, reverse=True)
        return merged

    try:
        return await asyncio.wait_for(_inner(), timeout=_WEB_ILLUST_BUDGET_SEC)
    except (asyncio.TimeoutError, Exception):
        return []


async def _download_image_url(url: str, filename: str) -> Path | None:
    """下载远程图片到 generated/ppt_images。"""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=_image_http_timeout(), follow_redirects=True) as client:
            resp = await client.get(
                url,
                headers={"User-Agent": _DDG_UA},
            )
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").lower()
            data = resp.content
            if "image" not in ctype and not data.startswith(b"\x89PNG") and data[:2] != b"\xff\xd8" and data[:3] != b"GIF":
                return None
            if len(data) < 4096:
                return None
            out = _illustrations_dir() / filename
            out.write_bytes(data)
            return out
    except Exception:
        return None


async def _fetch_web_illustration(
    query: str,
    filename: str,
    *,
    used_urls: set[str] | None = None,
    web_query: str = "",
    extra_queries: list[str] | None = None,
    relevance_text: str = "",
    max_tries: int | None = None,
) -> tuple[Path | None, dict]:
    """按检索词联网取图；多组查询 + 内容相关性排序，跳过已用 URL。"""
    import asyncio

    used = used_urls if used_urls is not None else set()
    try_limit = max(max_tries or _MAX_IMAGE_DOWNLOAD_TRIES, _MAX_IMAGE_DOWNLOAD_TRIES)

    async def _inner() -> tuple[Path | None, dict]:
        query_list = list(
            dict.fromkeys(
                q.strip()
                for q in [query, web_query, *(extra_queries or [])]
                if q and str(q).strip()
            )
        )[:5]
        candidates: list[dict] = []
        seen_urls: set[str] = set()
        for q in query_list:
            batch = await _search_web_images(q, web_query=web_query or q)
            for item in batch:
                url = str(item.get("url") or "")
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                candidates.append(item)
            if len(candidates) >= try_limit * 3:
                break

        if relevance_text and candidates:
            candidates = _rank_image_candidates(candidates, relevance_text)

        meta: dict = {}
        for item in candidates[: max(try_limit * 4, 12)]:
            url = str(item.get("url") or "")
            if not url or url in used:
                continue
            path = await _download_image_url(url, filename)
            if path is None:
                continue
            used.add(url)
            meta = {
                "remote_url": url,
                "provider": item.get("provider") or "web",
                "source_name": item.get("source") or "",
                "attribution": item.get("title") or "",
                "landing": item.get("foreign_landing_url") or "",
            }
            return path, meta
        return None, {}

    try:
        return await asyncio.wait_for(_inner(), timeout=_WEB_ILLUST_BUDGET_SEC)
    except (asyncio.TimeoutError, Exception):
        return None, {}


def _image_relevance_terms(text: str) -> list[str]:
    import re

    raw = (text or "").strip().lower()
    if not raw:
        return []
    terms: list[str] = []
    for zh, en in _IMAGE_QUERY_TRANSLATIONS.items():
        if zh in raw:
            terms.extend(en.lower().split())
    terms.extend(re.findall(r"[a-z][a-z0-9+._-]{2,}", raw))
    for chunk in re.findall(r"[\u4e00-\u9fff]{2,8}", raw):
        terms.append(chunk)
    return list(dict.fromkeys(t for t in terms if t))


def _rank_image_candidates(candidates: list[dict], relevance_text: str) -> list[dict]:
    """按与 PPT 主题/本页内容的相关性对候选图排序。"""
    terms = _image_relevance_terms(relevance_text)
    if not terms:
        return candidates

    def _score(item: dict) -> int:
        blob = " ".join(
            [
                str(item.get("title") or ""),
                str(item.get("url") or ""),
                str(item.get("source") or ""),
                str(item.get("provider") or ""),
            ]
        ).lower()
        score = _host_score(str(item.get("url") or ""))
        for term in terms:
            if term in blob:
                score += 6 if len(term) >= 4 else 3
        return score

    return sorted(candidates, key=_score, reverse=True)


def _generate_fallback_illustration(
    keyword: str,
    style: str,
    filename: str,
    *,
    category: str = "",
    slide_title: str = "",
    seed: int = 0,
    tip: str = "",
) -> Path:
    """联网失败时：按分类用不同主色与构图生成本页插画。"""
    from PIL import Image, ImageDraw, ImageFont

    style = resolve_style(style)
    theme = THEMES[style]
    # 分类主色，避免所有页都是同一科技蓝块
    category_colors = {
        "趋势洞察": (36, 107, 254),
        "技术架构": (14, 165, 233),
        "安全治理": (220, 38, 38),
        "流程落地": (16, 185, 129),
        "知识检索": (168, 85, 247),
        "数据分析": (245, 158, 11),
        "业务场景": (59, 130, 246),
        "团队协同": (236, 72, 153),
        "价值评估": (234, 179, 8),
        "总结展望": (99, 102, 241),
        "智能能力": (6, 182, 212),
        "商务科技": (100, 116, 139),
    }
    accent_t = category_colors.get(category) or (theme["accent"][0], theme["accent"][1], theme["accent"][2])
    bg = theme["bg"]
    card = theme["card"]
    ox = (seed % 97) - 48
    oy = ((seed // 97) % 71) - 35
    img = Image.new("RGB", (960, 540), (bg[0], bg[1], bg[2]))
    draw = ImageDraw.Draw(img)
    draw.ellipse((520 + ox, -80 + oy, 1100 + ox, 420 + oy), fill=accent_t)
    draw.ellipse((-140 + ox // 2, 280, 300 + ox // 2, 720), fill=(card[0], card[1], card[2]))
    draw.rectangle((0, 400, 960, 540), fill=(card[0], card[1], card[2]))

    variants: dict[str, list[tuple[int, int, int, int]]] = {
        "趋势洞察": [(80, 70, 360, 300), (400, 110, 640, 310)],
        "技术架构": [(70, 80, 300, 330), (340, 80, 580, 190), (340, 210, 580, 330)],
        "安全治理": [(220, 60, 540, 340)],
        "流程落地": [(50, 150, 210, 240), (240, 150, 400, 240), (430, 150, 590, 240)],
        "知识检索": [(90, 90, 540, 310)],
        "数据分析": [(70, 280, 170, 360), (200, 200, 300, 360), (330, 140, 430, 360), (460, 90, 560, 360)],
        "业务场景": [(100, 90, 430, 330)],
        "团队协同": [(80, 120, 250, 300), (280, 120, 450, 300), (480, 120, 650, 300)],
        "价值评估": [(80, 110, 560, 310)],
        "总结展望": [(120, 90, 520, 320)],
        "智能能力": [(140, 70, 500, 340)],
        "商务科技": [(48 + (seed % 40), 60, 420 + (seed % 40), 360)],
    }
    boxes = variants.get(category) or variants["商务科技"]
    for box in boxes:
        x1, y1, x2, y2 = box
        draw.rounded_rectangle(
            (x1, y1, x2, y2),
            radius=22,
            fill=(card[0], card[1], card[2]),
            outline=accent_t,
            width=3,
        )
    badge = {
        "趋势洞察": "Trend",
        "技术架构": "Arch",
        "安全治理": "Sec",
        "流程落地": "Flow",
        "知识检索": "KB",
        "数据分析": "Data",
        "业务场景": "Biz",
        "团队协同": "Team",
        "价值评估": "ROI",
        "总结展望": "Next",
        "智能能力": "AI",
    }.get(category, "PPT")
    draw.ellipse((48, 48, 148, 148), fill=accent_t)
    try:
        font_badge = ImageFont.truetype("msyh.ttc", 22)
        font_title = ImageFont.truetype("msyh.ttc", 32)
        font_body = ImageFont.truetype("msyh.ttc", 18)
    except OSError:
        font_badge = ImageFont.load_default()
        font_title = font_badge
        font_body = font_badge
    draw.text((62, 82), badge[:5], fill=(255, 255, 255), font=font_badge)
    heading = (slide_title or "内容页").strip()[:16]
    sub = (category or "自动配图")[:12]
    tip_line = (tip or keyword or "").strip()[:28]
    draw.text((72, 418), heading, fill=(theme["title"][0], theme["title"][1], theme["title"][2]), font=font_title)
    draw.text(
        (72, 462),
        f"{sub}" + (f"  ·  {tip_line}" if tip_line else ""),
        fill=(theme["muted"][0], theme["muted"][1], theme["muted"][2]),
        font=font_body,
    )
    out = _illustrations_dir() / filename
    img.save(out, format="PNG")
    return out


def _emergency_slide_image(
    slide: dict,
    *,
    index: int,
    style: str,
    refresh: bool = False,
    deck_title: str = "",
) -> dict:
    """配图链路异常时的最后兜底：仅生成本地插画，不依赖联网。"""
    import random

    stitle = str(slide.get("title") or f"第 {index + 1} 页")
    bullets = slide.get("bullets") or []
    content = str(slide.get("content") or "")
    meta = _prompt_for_slide(
        stitle, bullets, content, deck_title=deck_title, index=index, style=style
    )
    keyword = str(meta["keyword"])
    category = str(meta["category"])
    seed = int(meta["seed"])
    if refresh:
        seed = (seed + random.randint(1, 99999)) % (2**31)
    tip = str(meta.get("tip") or "")
    file_id = uuid.uuid4().hex[:10]
    filename = f"illust_{file_id}.png"
    path = _generate_fallback_illustration(
        keyword,
        style,
        filename,
        category=category,
        slide_title=stitle,
        seed=seed,
        tip=tip,
    )
    return {
        "filename": path.name,
        "path": str(path.resolve()),
        "url": f"/api/v1/ppt/image/{path.name}",
        "keyword": keyword,
        "source": "generated",
        "category": category,
        "search_query": str(meta["search_query"]),
    }


async def _illustrate_one_slide(
    slide: dict,
    *,
    index: int,
    style: str,
    used_urls: set[str],
    refresh: bool = False,
    deck_title: str = "",
) -> dict | None:
    """为单页配图：按整份主题 + 本页内容联网检索公开图库，失败再本地差异化插画。"""
    try:
        return await _illustrate_one_slide_impl(
            slide,
            index=index,
            style=style,
            used_urls=used_urls,
            refresh=refresh,
            deck_title=deck_title,
        )
    except Exception as exc:
        logger.warning("_illustrate_one_slide failed, emergency fallback: %s", exc)
        return _emergency_slide_image(
            slide, index=index, style=style, refresh=refresh, deck_title=deck_title
        )


async def _illustrate_one_slide_impl(
    slide: dict,
    *,
    index: int,
    style: str,
    used_urls: set[str],
    refresh: bool = False,
    deck_title: str = "",
) -> dict | None:
    """为单页配图：按整份主题 + 本页内容联网检索公开图库，失败再本地差异化插画。"""
    import random

    stitle = slide.get("title") or f"第 {index + 1} 页"
    bullets = slide.get("bullets") or []
    content = str(slide.get("content") or "")
    meta = _prompt_for_slide(
        stitle, bullets, content, deck_title=deck_title, index=index, style=style
    )
    query = str(meta["search_query"])
    web_query = str(meta.get("web_query") or query)
    extra_queries = meta.get("search_queries") if isinstance(meta.get("search_queries"), list) else []
    relevance_text = str(meta.get("relevance_text") or f"{deck_title} {stitle}")
    keyword = str(meta["keyword"])
    category = str(meta["category"])
    seed = int(meta["seed"])
    if refresh:
        seed = (seed + random.randint(1, 99999)) % (2**31)
    tip = str(meta.get("tip") or "")
    file_id = uuid.uuid4().hex[:10]
    filename = f"illust_{file_id}.png"

    max_tries = 8 if (used_urls and len(used_urls) > 0) or refresh else _MAX_IMAGE_DOWNLOAD_TRIES
    path, web_meta = await _fetch_web_illustration(
        query,
        filename,
        used_urls=used_urls,
        web_query=web_query,
        extra_queries=extra_queries,
        relevance_text=relevance_text,
        max_tries=max_tries,
    )
    source = "web"
    if path is None:
        path = _generate_fallback_illustration(
            keyword,
            style,
            filename,
            category=category,
            slide_title=stitle,
            seed=seed,
            tip=tip,
        )
        source = "generated"

    image = {
        "filename": path.name,
        "path": str(path.resolve()),
        "url": f"/api/v1/ppt/image/{path.name}",
        "keyword": keyword,
        "source": source,
        "category": category,
        "search_query": query,
    }
    if web_meta:
        image["remote_url"] = web_meta.get("remote_url") or ""
        image["provider"] = web_meta.get("provider") or ""
        image["attribution"] = web_meta.get("attribution") or ""
        if web_meta.get("landing"):
            image["landing"] = web_meta["landing"]
    try:
        object_key = f"ppt/images/{path.name}"
        minio_service.upload_bytes(
            object_key=object_key,
            data=path.read_bytes(),
            content_type="image/png",
        )
        image["object_key"] = object_key
    except Exception:
        pass
    return image


async def illustrate_single_slide(
    slide: dict,
    *,
    page: int,
    style: str = "科技蓝",
    exclude_urls: list[str] | None = None,
    refresh: bool = False,
    deck_title: str = "",
) -> dict | None:
    """为指定页单独配图（素材推荐「换一张」等场景，不受「第 1 页=封面跳过」限制）。"""
    if not isinstance(slide, dict):
        return None
    stitle = str(slide.get("title") or "").strip()
    index = max(0, page - 1)
    total = max(page, index + 1)
    if index == 0 or _is_toc(stitle, index) or _is_closing(stitle, index, total):
        return None

    used: set[str] = set()
    for raw in exclude_urls or []:
        u = str(raw or "").strip()
        if u:
            used.add(u)

    existing = slide.get("image") if isinstance(slide.get("image"), dict) else {}
    for key in ("remote_url", "url", "landing"):
        v = str(existing.get(key) or "").strip()
        if v:
            used.add(v)

    payload = {k: v for k, v in slide.items() if k != "image"}
    return await _illustrate_one_slide(
        payload,
        index=index,
        style=resolve_style(style),
        used_urls=used,
        refresh=refresh,
        deck_title=deck_title,
    )


async def illustrate_outline(
    outline: dict,
    *,
    style: str = "科技蓝",
    deck_title: str = "",
) -> dict:
    """为内容页自动配图：按每页标题/要点联网检索公开官方图源。

    封面/目录/结尾跳过。产物落 generated/，导出可嵌入。
    """
    import asyncio

    style = resolve_style(style)
    title = outline.get("title") or deck_title or "演示文稿"
    raw_slides = outline.get("slides") or []
    if not isinstance(raw_slides, list):
        raw_slides = []
    slides = _normalize_slides(raw_slides, max(len(raw_slides), 1), title)

    jobs: list[tuple[int, dict]] = []
    for index, slide in enumerate(slides):
        stitle = slide.get("title") or f"第 {index + 1} 页"
        if index == 0 or _is_toc(stitle, index) or _is_closing(stitle, index, len(slides)):
            continue
        jobs.append((index, slide))

    # 并行配图：联网有单页预算，失败快速走本地插画
    used_urls: set[str] = set()
    illustrated = 0
    web_count = 0
    generated_count = 0

    async def _one(index: int, slide: dict) -> tuple[int, dict | None]:
        try:
            image = await _illustrate_one_slide(
                slide, index=index, style=style, used_urls=used_urls, deck_title=title
            )
            return index, image
        except Exception:
            return index, None

    results = await asyncio.gather(*(_one(index, slide) for index, slide in jobs))
    for index, image in results:
        if not image:
            continue
        slides[index]["image"] = image
        illustrated += 1
        if str(image.get("source") or "") == "web":
            web_count += 1
        else:
            generated_count += 1

    return {
        "title": title,
        "subtitle": outline.get("subtitle") or "AI Agent 智能自动化办公系统",
        "slides": slides,
        "illustrated_count": illustrated,
        "web_count": web_count,
        "generated_count": generated_count,
        "style": style,
    }


def upload_ppt_artifact(path: Path) -> dict[str, str | int]:
    data = path.read_bytes()
    object_key = f"ppt/{path.name}"
    minio_service.upload_bytes(
        object_key=object_key,
        data=data,
        content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )
    return {
        "name": path.name,
        "size": len(data),
        "url": f"/api/v1/ppt/download/{path.name}",
        "object_key": object_key,
    }
