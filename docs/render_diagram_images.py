# -*- coding: utf-8 -*-
"""生成工作流/多Agent 结构图 PNG（Pillow，Windows 中文字体）。"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DOCS = Path(__file__).resolve().parent
DESKTOP = Path.home() / "Desktop"
FONT_PATH = Path(r"C:\Windows\Fonts\msyh.ttc")


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(FONT_PATH), size=size)
    except OSError:
        return ImageFont.load_default()


def text_size(draw: ImageDraw.ImageDraw, text: str, fnt) -> tuple[int, int]:
    box = draw.multiline_textbbox((0, 0), text, font=fnt, spacing=4, align="center")
    return box[2] - box[0], box[3] - box[1]


def rounded_box(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    text: str,
    *,
    fill: str,
    outline: str,
    fnt,
    radius: int = 12,
):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=2)
    x1, y1, x2, y2 = xy
    tw, th = text_size(draw, text, fnt)
    draw.multiline_text(
        ((x1 + x2 - tw) / 2, (y1 + y2 - th) / 2),
        text,
        font=fnt,
        fill="#0f172a",
        spacing=4,
        align="center",
    )


def arrow(draw: ImageDraw.ImageDraw, x1, y1, x2, y2, color="#64748b"):
    draw.line((x1, y1, x2, y2), fill=color, width=2)
    if y2 > y1:
        draw.polygon([(x2 - 6, y2 - 10), (x2 + 6, y2 - 10), (x2, y2)], fill=color)
    elif y2 < y1:
        draw.polygon([(x2 - 6, y2 + 10), (x2 + 6, y2 + 10), (x2, y2)], fill=color)
    else:
        if x2 > x1:
            draw.polygon([(x2 - 10, y2 - 6), (x2 - 10, y2 + 6), (x2, y2)], fill=color)
        else:
            draw.polygon([(x2 + 10, y2 - 6), (x2 + 10, y2 + 6), (x2, y2)], fill=color)


def save(img: Image.Image, name: str):
    for folder in (DOCS, DESKTOP):
        path = folder / f"{name}.png"
        img.save(path, "PNG")
        print(f"OK: {path}")


def render_compare() -> Image.Image:
    w, h = 1400, 1000
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)
    title_f, sub_f, col_f, box_f = font(28), font(16), font(20), font(14)

    draw.text((w // 2, 40), "图一：工作流 vs 多 Agent 对比结构图", font=title_f, fill="#0f172a", anchor="mm")
    draw.text((w // 2, 78), "同一底层模块 · 不同编排方式", font=sub_f, fill="#475569", anchor="mm")

    draw.text((350, 120), "工作流", font=col_f, fill="#1d4ed8", anchor="mm")
    draw.text((1050, 120), "多 Agent", font=col_f, fill="#047857", anchor="mm")

    wf = [
        "入口：邮件触发 / 画布运行",
        "图：画布配置 → 多节点有向图",
        "调度：按节点类型分发执行",
        "邮件：仅信息提取走邮件Agent",
        "回复：编排层本地生成草稿",
        "卡点：人工审核必停 + 恢复执行",
        "结束：自动发送 或 归档",
    ]
    ma = [
        "入口：运行协同任务",
        "图：固定 规划器 → 执行器",
        "调度：按Agent编号逐个调用",
        "邮件：提取 + 写回复都走邮件Agent",
        "回复：多源结果综合合成",
        "卡点：无分步暂停，结果落草稿",
        "结束：草稿邮件ID + 模块跳转链接",
    ]

    def column(items, x, color_fill, color_line, cx):
        y = 160
        prev_bottom = None
        for item in items:
            box_h = 62
            rounded_box(draw, (x, y, x + 460, y + box_h), item, fill=color_fill, outline=color_line, fnt=box_f)
            if prev_bottom is not None:
                arrow(draw, cx, prev_bottom, cx, y, color_line)
            prev_bottom = y + box_h
            y += box_h + 18
        return prev_bottom, cx

    wf_bottom, wf_cx = column(wf, 120, "#eff6ff", "#2563eb", 350)
    ma_bottom, ma_cx = column(ma, 820, "#ecfdf5", "#059669", 1050)

    shared_y = 860
    rounded_box(
        draw,
        (260, shared_y, 1140, shared_y + 90),
        "共享执行域\n邮件 / 知识库 / 表格 接口  ·  所有者令牌鉴权",
        fill="#f1f5f9",
        outline="#475569",
        fnt=font(15, True),
    )
    arrow(draw, wf_cx, wf_bottom, 500, shared_y, "#2563eb")
    arrow(draw, ma_cx, ma_bottom, 900, shared_y, "#059669")
    return img


def render_complex() -> Image.Image:
    w, h = 1100, 1700
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)
    title_f, sub_f, box_f, small_f = font(24), font(13), font(13), font(12)
    cx = w // 2

    draw.text((cx, 36), "图二：多 Agent 复杂任务执行图（询价综合）", font=title_f, fill="#0f172a", anchor="mm")
    draw.text(
        (cx, 68),
        "理解询价邮件 + 检索报价条款 + 核对销售表 → 对外草稿 + 内部风险 3 条",
        font=sub_f,
        fill="#475569",
        anchor="mm",
    )

    y = 110
    bw = 440

    def node(text, fill="#eff6ff", outline="#2563eb", height=58):
        nonlocal y
        rounded_box(draw, (cx - bw // 2, y, cx + bw // 2, y + height), text, fill=fill, outline=outline, fnt=box_f)
        top, bottom = y, y + height
        y += height + 20
        return top, bottom

    tops = []
    for t in [
        ("用户输入\n任务描述 + 邮件ID + 文件ID", "#eff6ff", "#2563eb", 64),
        ("接口：运行协同任务", "#eff6ff", "#2563eb", 56),
        ("规划器", "#e0e7ff", "#4338ca", 56),
        ("大模型可用？", "#fef9c3", "#ca8a04", 56),
    ]:
        top, bottom = node(*t)
        if tops:
            arrow(draw, cx, tops[-1], cx, top)
        tops.append(bottom)

    by = y
    rounded_box(draw, (90, by, 390, by + 68), "大模型智能规划\n选择 Agent 列表", fill="#ecfdf5", outline="#059669", fnt=box_f)
    rounded_box(draw, (710, by, 1010, by + 68), "关键词规则兜底\n匹配 Agent", fill="#ecfdf5", outline="#059669", fnt=box_f)
    arrow(draw, cx, tops[-1], 240, by, "#059669")
    draw.text((320, tops[-1] + 4), "是", font=small_f, fill="#059669")
    arrow(draw, cx, tops[-1], 860, by, "#059669")
    draw.text((780, tops[-1] + 4), "否", font=small_f, fill="#059669")
    y = by + 88
    top, bottom = node("执行器", "#e0e7ff", "#4338ca", 56)
    arrow(draw, 240, by + 68, cx, top)
    arrow(draw, 860, by + 68, cx, top)

    ay = y
    agents = [
        (70, "邮件Agent\n提取诉求 + 生成回复"),
        (400, "知识库Agent\n检索报价/交付条款"),
        (730, "表格Agent\n分析库存/区域业绩"),
    ]
    for ax, text in agents:
        rounded_box(draw, (ax, ay, ax + 300, ay + 78), text, fill="#f0fdfa", outline="#0f766e", fnt=font(12))
        arrow(draw, cx, bottom, ax + 150, ay, "#0f766e")
    y = ay + 98
    top, bottom = node("询价综合任务？\n邮件 + 知识库 + 表格", "#fef9c3", "#ca8a04", 64)
    for ax, _ in agents:
        arrow(draw, ax + 150, ay + 78, cx, top, "#ca8a04")

    sy = y
    rounded_box(
        draw,
        (80, sy, 460, sy + 88),
        "综合合成\n① 可对外回复草稿\n② 内部风险提示 3 条",
        fill="#fce7f3",
        outline="#db2777",
        fnt=font(12),
    )
    rounded_box(draw, (640, sy, 1020, sy + 68), "汇总各 Agent 输出说明", fill="#f8fafc", outline="#64748b", fnt=box_f)
    arrow(draw, cx, bottom, 270, sy, "#db2777")
    draw.text((350, bottom + 4), "是", font=small_f, fill="#db2777")
    arrow(draw, cx, bottom, 830, sy, "#64748b")
    draw.text((760, bottom + 4), "否", font=small_f, fill="#64748b")

    my = sy + 108
    top, bottom = node("写入邮件草稿箱\n标记：多Agent草稿", "#dcfce7", "#16a34a", 68)
    arrow(draw, 270, sy + 88, cx, top, "#16a34a")
    arrow(draw, 830, sy + 68, cx, top, "#16a34a")

    prev_bottom = bottom
    top, bottom = node("返回前端\n执行日志 / 协同拓扑 / 最终输出 / 草稿邮件ID", "#eff6ff", "#2563eb", 76)
    arrow(draw, cx, prev_bottom, cx, top)
    return img


def main():
    save(render_compare(), "图一_工作流与多Agent对比结构图")
    save(render_complex(), "图二_多Agent复杂任务执行图")


if __name__ == "__main__":
    main()
