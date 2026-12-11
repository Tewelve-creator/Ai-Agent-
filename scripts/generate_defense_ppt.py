# -*- coding: utf-8 -*-
"""Generate detailed defense PPT with concept/principle slides."""
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

OUT = Path(r"C:\Users\zhous\Desktop\答辩演示-RAG与BrowserAgent-详细版.pptx")

NAVY = RGBColor(0x21, 0x29, 0x5C)
TEAL = RGBColor(0x02, 0x80, 0x90)
SEA = RGBColor(0x00, 0xA8, 0x96)
MINT = RGBColor(0x02, 0xC3, 0x9A)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
DARK = RGBColor(0x1E, 0x29, 0x3B)
CODE_BG = RGBColor(0x1E, 0x1E, 0x2E)
CODE_TX = RGBColor(0xE2, 0xE8, 0xF0)
OFF = RGBColor(0xF4, 0xF7, 0xF6)
MUTED = RGBColor(0x64, 0x74, 0x8B)
LIGHT_TEAL = RGBColor(0xE0, 0xF2, 0xF1)


def set_slide_bg(slide, rgb: RGBColor) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = rgb


def add_title_bar(slide, title: str, section: str = "") -> None:
    bar = slide.shapes.add_shape(1, Inches(0), Inches(0), Inches(10), Inches(0.55))
    bar.fill.solid()
    bar.fill.fore_color.rgb = TEAL
    bar.line.fill.background()
    if section:
        tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.1), Inches(9), Inches(0.25))
        p = tb.text_frame.paragraphs[0]
        p.text = section
        p.font.size = Pt(11)
        p.font.color.rgb = MINT
        p.font.name = "Calibri"
    box = slide.shapes.add_textbox(Inches(0.5), Inches(0.62), Inches(9), Inches(0.55))
    p = box.text_frame.paragraphs[0]
    p.text = title
    p.font.size = Pt(24)
    p.font.bold = True
    p.font.color.rgb = DARK
    p.font.name = "Georgia"


def add_bullets(slide, items, left=0.55, top=1.35, width=9.0, size=14, color=DARK, height=3.8):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = item
        p.font.size = Pt(size)
        p.font.color.rgb = color
        p.font.name = "Calibri"
        p.space_after = Pt(5)


def add_quote(slide, text: str, top=4.85):
    shape = slide.shapes.add_shape(1, Inches(0.55), Inches(top), Inches(8.9), Inches(0.55))
    shape.fill.solid()
    shape.fill.fore_color.rgb = LIGHT_TEAL
    shape.line.color.rgb = SEA
    box = slide.shapes.add_textbox(Inches(0.75), Inches(top + 0.06), Inches(8.5), Inches(0.45))
    p = box.text_frame.paragraphs[0]
    p.text = f"💡 {text}"
    p.font.size = Pt(12)
    p.font.color.rgb = TEAL
    p.font.name = "Calibri"


def add_concept_box(slide, label: str, content: str, x, y, w, h, fill=WHITE):
    sh = slide.shapes.add_shape(1, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid()
    sh.fill.fore_color.rgb = fill
    sh.line.color.rgb = SEA
    lbl = slide.shapes.add_textbox(Inches(x + 0.12), Inches(y + 0.1), Inches(w - 0.24), Inches(0.35))
    lbl.text_frame.paragraphs[0].text = label
    lbl.text_frame.paragraphs[0].font.size = Pt(13)
    lbl.text_frame.paragraphs[0].font.bold = True
    lbl.text_frame.paragraphs[0].font.color.rgb = TEAL
    body = slide.shapes.add_textbox(Inches(x + 0.12), Inches(y + 0.45), Inches(w - 0.24), Inches(h - 0.55))
    tf = body.text_frame
    tf.word_wrap = True
    tf.paragraphs[0].text = content
    tf.paragraphs[0].font.size = Pt(11)
    tf.paragraphs[0].font.color.rgb = DARK
    tf.paragraphs[0].font.name = "Calibri"


def add_compare_columns(slide, left_title, left_items, right_title, right_items, top=1.35):
    for col, title, items, x in [(0, left_title, left_items, 0.5), (1, right_title, right_items, 5.15)]:
        sh = slide.shapes.add_shape(1, Inches(x), Inches(top), Inches(4.35), Inches(3.35))
        sh.fill.solid()
        sh.fill.fore_color.rgb = WHITE if col == 0 else LIGHT_TEAL
        sh.line.color.rgb = TEAL if col == 0 else SEA
        t = slide.shapes.add_textbox(Inches(x + 0.15), Inches(top + 0.12), Inches(4.05), Inches(0.35))
        t.text_frame.paragraphs[0].text = title
        t.text_frame.paragraphs[0].font.size = Pt(14)
        t.text_frame.paragraphs[0].font.bold = True
        t.text_frame.paragraphs[0].font.color.rgb = TEAL if col == 0 else SEA
        add_bullets(slide, items, left=x + 0.15, top=top + 0.55, width=4.05, size=12, height=2.6)


def add_code_slide(prs, title, section, file_hint, code):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, OFF)
    add_title_bar(slide, title, section)
    bg = slide.shapes.add_shape(1, Inches(0.5), Inches(1.25), Inches(9), Inches(3.95))
    bg.fill.solid()
    bg.fill.fore_color.rgb = CODE_BG
    bg.line.fill.background()
    hint = slide.shapes.add_textbox(Inches(0.65), Inches(1.32), Inches(8.7), Inches(0.25))
    hint.text_frame.paragraphs[0].text = file_hint
    hint.text_frame.paragraphs[0].font.size = Pt(10)
    hint.text_frame.paragraphs[0].font.color.rgb = MINT
    hint.text_frame.paragraphs[0].font.name = "Consolas"
    body = slide.shapes.add_textbox(Inches(0.65), Inches(1.62), Inches(8.7), Inches(3.4))
    tf = body.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    tf.paragraphs[0].text = code.strip()
    tf.paragraphs[0].font.size = Pt(9)
    tf.paragraphs[0].font.color.rgb = CODE_TX
    tf.paragraphs[0].font.name = "Consolas"


def add_flow(slide, steps, top=1.45):
    x = 0.35
    w = min(1.45, 8.5 / max(len(steps), 1))
    gap = 0.22
    for i, label in enumerate(steps):
        shape = slide.shapes.add_shape(1, Inches(x), Inches(top), Inches(w), Inches(0.6))
        shape.fill.solid()
        shape.fill.fore_color.rgb = SEA if i % 2 else TEAL
        shape.line.fill.background()
        box = slide.shapes.add_textbox(Inches(x), Inches(top + 0.1), Inches(w), Inches(0.42))
        p = box.text_frame.paragraphs[0]
        p.text = label
        p.font.size = Pt(10)
        p.font.bold = True
        p.font.color.rgb = WHITE
        p.font.name = "Calibri"
        p.alignment = PP_ALIGN.CENTER
        if i < len(steps) - 1:
            arr = slide.shapes.add_textbox(Inches(x + w + 0.02), Inches(top + 0.08), Inches(gap), Inches(0.35))
            arr.text_frame.paragraphs[0].text = "→"
            arr.text_frame.paragraphs[0].font.size = Pt(14)
            arr.text_frame.paragraphs[0].font.color.rgb = MUTED
        x += w + gap


def light_concept_slide(prs, section, title):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, OFF)
    add_title_bar(slide, title, section)
    return slide


def dark_title_slide(prs, title, subtitle=""):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(s, NAVY)
    accent = s.shapes.add_shape(1, Inches(0), Inches(0), Inches(0.12), Inches(5.625))
    accent.fill.solid()
    accent.fill.fore_color.rgb = MINT
    accent.line.fill.background()
    t = s.shapes.add_textbox(Inches(0.55), Inches(2.0), Inches(8.9), Inches(0.8))
    t.text_frame.paragraphs[0].text = title
    t.text_frame.paragraphs[0].font.size = Pt(32)
    t.text_frame.paragraphs[0].font.bold = True
    t.text_frame.paragraphs[0].font.color.rgb = WHITE
    t.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
    if subtitle:
        st = s.shapes.add_textbox(Inches(0.55), Inches(2.85), Inches(8.9), Inches(0.5))
        st.text_frame.paragraphs[0].text = subtitle
        st.text_frame.paragraphs[0].font.size = Pt(16)
        st.text_frame.paragraphs[0].font.color.rgb = MINT
        st.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
    return s


def main():
    prs = Presentation()
    prs.slide_width = Inches(10)
    prs.slide_height = Inches(5.625)

    # ===== 封面 =====
    s = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(s, NAVY)
    bar = s.shapes.add_shape(1, Inches(0), Inches(4.8), Inches(10), Inches(0.85))
    bar.fill.solid()
    bar.fill.fore_color.rgb = TEAL
    bar.line.fill.background()
    for y, txt, sz, bold, col in [
        (1.1, "AI 智能自动化办公系统", 34, True, WHITE),
        (2.0, "RAG 知识库 · 浏览器 Agent 答辩（详细版）", 20, False, MINT),
        (5.0, "答辩人：周生栋  |  http://127.0.0.1:5173", 13, False, WHITE),
    ]:
        tb = s.shapes.add_textbox(Inches(0.6), Inches(y), Inches(8.8), Inches(0.7))
        p = tb.text_frame.paragraphs[0]
        p.text, p.font.size, p.font.bold, p.font.color.rgb = txt, Pt(sz), bold, col

    # ===== 目录 =====
    s = light_concept_slide(prs, "OVERVIEW", "答辩目录")
    toc = [
        ("一、开场", "项目定位 · RAG 整体架构"),
        ("二、核心概念", "Chunk · Embedding · BM25 · 向量检索 · Hybrid"),
        ("三、代码实现", "分块 · 向量化 · 混合检索 · 回答生成"),
        ("四、演示流程", "知识库操作 · 问答 · 高级检索 · 拒答"),
        ("五、Browser Agent", "搜索 · 抓取 · 研究 · SSRF 安全"),
    ]
    y = 1.35
    for part, desc in toc:
        add_concept_box(s, part, desc, 0.5, y, 9, 0.62, LIGHT_TEAL if y % 0.7 else WHITE)
        y += 0.72

    # ===== PART 1 开场 =====
    dark_title_slide(prs, "第一部分", "项目定位与技术架构")

    s = light_concept_slide(prs, "PART 1", "第 0 步 · 项目开场")
    add_bullets(s, [
        "企业智能自动化办公系统 — 我负责 RAG 知识库 + 浏览器 Agent",
        "RAG：基于企业内部文档的可信问答（制度、流程、政策）",
        "Browser Agent：搜索整理外部网页信息（实时、公开资料）",
        "技术栈：React + FastAPI + PostgreSQL(pgvector) + MinIO + Redis",
    ])
    add_quote(s, "RAG 处理内部知识，Browser 处理外部信息，两者互补")

    s = light_concept_slide(prs, "PART 1", "什么是 RAG？")
    add_concept_box(s, "定义", "RAG = Retrieval-Augmented Generation（检索增强生成）\n大模型不直接凭记忆回答，而是先从知识库检索相关片段，再基于证据生成答案。", 0.5, 1.3, 9, 0.85, LIGHT_TEAL)
    add_flow(s, ["用户提问", "检索 Recall", "TopK 证据", "LLM 生成", "引用溯源"], 2.35)
    add_bullets(s, [
        "解决大模型幻觉：无依据时不应编造",
        "解决知识时效：企业制度可随时更新入库",
        "解决可追溯：回答必须能回到原文 Chunk",
    ], top=3.15, size=13)
    add_quote(s, "RAG 的核心不是「让模型更聪明」，而是「让模型有依据」")

    s = light_concept_slide(prs, "PART 1", "RAG 完整数据流水线")
    add_flow(s, ["上传文档", "解析", "Chunk 分块", "Embedding", "入库 pgvector"], 1.35)
    add_flow(s, ["用户提问", "Hybrid 检索", "Rerank", "TopK", "LLM + 引用"], 2.15)
    add_bullets(s, [
        "入库阶段（离线）：文档 → 结构化文本 → 分块 → 向量 → 持久化",
        "查询阶段（在线）：问题 → 检索 → 重排 → 选证据 → 生成回答",
        "本系统模型：multilingual-e5-small（本地 Embedding）+ DeepSeek（生成）",
    ], top=3.0, size=12)

    # ===== PART 2 核心概念 - Chunk =====
    dark_title_slide(prs, "第二部分", "核心概念详解")

    s = light_concept_slide(prs, "CONCEPT · Chunk", "什么是 Chunk（文档分块）？")
    add_concept_box(s, "概念", "Chunk = 从长文档中切分出的「最小检索单元」\n不是整份 Word/PDF，而是一段相对完整的制度语句或段落。", 0.5, 1.25, 4.3, 1.0)
    add_concept_box(s, "类比", "把一本厚手册拆成许多「索引卡片」\n每张卡片只写一条规则或一个段落，查问题时直接翻到相关卡片。", 5.0, 1.25, 4.5, 1.0)
    add_bullets(s, [
        "问答检索的基本单位是 Chunk，不是整份文档",
        "用户问「住宿标准」→ 应命中「住宿费用标准」片段，而非整本制度",
        "每个 Chunk 保存：正文、顺序号、页码/章节、Embedding 向量",
    ], top=2.45, size=13)

    s = light_concept_slide(prs, "CONCEPT · Chunk", "为什么必须分块？")
    add_compare_columns(s,
        "❌ 不分块的问题",
        ["整份文档作为一个检索单元", "问「住宿费」可能召回整本制度", "无关内容（交通/票据）混入上下文", "LLM 上下文有限，无法塞入全部文档"],
        "✅ 分块后的优势",
        ["每个 Chunk 聚焦单一主题", "精确命中「住宿标准」相关段落", "减少噪声，提高检索精度", "TopK 可组合多个相关片段"])

    s = light_concept_slide(prs, "CONCEPT · Chunk", "分块原理：如何切？")
    add_bullets(s, [
        "切分优先级：段落边界 → 标题边界 → 句子边界 → 超长才硬切",
        "不是每 700 字符机械截断，而是尽量保持制度语句完整",
        "识别：空行段落、Markdown 标题、数字编号、中文章节标题（第一章：）",
        "按句号/问号/感叹号/分号拆句，再合并到 chunk_size 限制内",
    ], top=1.3, size=13)
    add_concept_box(s, "Overlap 重叠机制（100 字符）",
        "Chunk1: ...员工返程后，应在五个工作日内\nChunk2: 五个工作日内提交报销申请...\n↑ 重叠区域保证关键规则不被截断到两个块里", 0.5, 3.5, 9, 1.15, LIGHT_TEAL)

    s = light_concept_slide(prs, "CONCEPT · Chunk", "本系统 Chunk 参数")
    table = s.shapes.add_table(4, 2, Inches(0.5), Inches(1.35), Inches(9), Inches(2.2)).table
    table.columns[0].width = Inches(2.5)
    table.columns[1].width = Inches(6.5)
    params = [
        ("参数", "说明"),
        ("rag_chunk_size = 700", "每个 Chunk 目标长度 700 字符（非 Token）"),
        ("rag_chunk_overlap = 100", "相邻 Chunk 重叠 100 字符，保留上下文衔接"),
        ("切分函数 chunk_text()", "按段落/句子边界切分，超长单元才硬切"),
    ]
    for r, (a, b) in enumerate(params):
        for c, val in enumerate([a, b]):
            cell = table.cell(r, c)
            cell.text = val
            for p in cell.text_frame.paragraphs:
                p.font.size = Pt(12)
                if r == 0:
                    p.font.bold = True
                    p.font.color.rgb = WHITE
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = TEAL
    add_quote(s, "700/100 是字符长度配置，正式入库时由 settings 传入 chunk_text")

    add_code_slide(prs, "代码讲解 · Chunk 分块实现", "CODE · Chunk",
        "backend/app/services/rag_service.py · ingest_document / chunk_text",
        """# 入库调用链
upload → ingest_document → parse_document_with_meta
       → _chunk_segments(segments, chunk_size=700, overlap=100)
       → embed_texts → 写入 Chunk 表

def chunk_text(text, chunk_size=700, overlap=100):
    # 1. 按段落/标题拆分
    for paragraph in re.split(r"\\n{2,}|\\n(?=#{1,6}|\\d+[.、])", value):
        sentences = re.split(r"(?<=[。！？；.!?;])\\s*", paragraph)
    # 2. 合并句子直到 <= chunk_size
    if len(candidate) <= chunk_size:
        current = candidate
    else:
        chunks.append(current)
        prefix = current[-overlap:]  # 重叠 100 字符
        current = f"{prefix}\\n{unit}"
    # 3. 保存 Chunk(document_id, chunk_index, content, embedding)""")

    # ===== Embedding =====
    s = light_concept_slide(prs, "CONCEPT · Embedding", "什么是 Embedding（向量化）？")
    add_concept_box(s, "概念",
        "Embedding = 把文本转换成一组固定长度的数字向量\n"
        "例：「员工返程后五个工作日内提交报销」→ [0.12, -0.08, 0.36, ...]（384 维）",
        0.5, 1.25, 9, 0.9, LIGHT_TEAL)
    add_bullets(s, [
        "计算机无法直接理解文字含义，但可计算向量之间的距离",
        "语义相近的文本 → 向量距离更近（余弦相似度更高）",
        "用户问「多久交报销」≈ 原文「五个工作日内提交」→ 向量可匹配",
        "每个 Chunk 入库时生成一次向量；提问时只生成问题向量",
    ], top=2.35, size=13)

    s = light_concept_slide(prs, "CONCEPT · Embedding", "Embedding 原理：语义空间")
    add_compare_columns(s,
        "关键词匹配（BM25）",
        ["必须包含相同或相近的词", "「报销期限」≠「多久交单」（字面不同）", "适合固定术语、数字、条款编号"],
        "向量语义匹配",
        ["理解语义相似性", "「多久交报销」≈「五个工作日内提交」", "适合口语化、同义表达、复杂描述"],
        top=1.3)
    add_concept_box(s, "本系统 Embedding 模型",
        "模型：intfloat/multilingual-e5-small（384 维，支持中英文）\n"
        "E5 前缀约定：passage: + 文档内容  |  query: + 用户问题\n"
        "存储：PostgreSQL pgvector + HNSW 索引加速相似度搜索", 0.5, 4.05, 9, 1.0)

    add_code_slide(prs, "代码讲解 · Embedding 实现", "CODE · Embedding",
        "backend/app/services/rag_service.py · embed_texts / embed_query",
        """# 文档入库：批量生成向量
texts = [p["text"] for p in pieces]
vectors = await embed_texts(texts)  # query=False → passage:

def _encode_local_model(texts, *, query: bool):
    prefix = "query: " if query else "passage: "
    prepared = [prefix + t.strip() for t in texts]
    vectors = model.encode(prepared, normalize_embeddings=True)
    return vectors  # 归一化后便于余弦相似度计算

async def embed_query(text: str) -> list[float]:
    return (await _try_local_model_embed([text], query=True))[0]

# 维度校验：防止错误向量污染数据库
if any(len(emb) != EMBEDDING_DIM for emb in vectors):
    raise RagError("Embedding 维度不匹配")""")

    # ===== BM25 =====
    s = light_concept_slide(prs, "CONCEPT · BM25", "什么是 BM25？")
    add_concept_box(s, "定义",
        "BM25 = Best Matching 25，经典概率检索算法（TF-IDF 的改进版）\n"
        "核心思想：查询词在文档中出现越多、越稀有 → 分数越高",
        0.5, 1.25, 9, 0.85, LIGHT_TEAL)
    add_bullets(s, [
        "TF（词频）：关键词在 Chunk 中出现次数越多，分数越高",
        "IDF（逆文档频率）：越稀有的词（如「五个工作日」）权重越大",
        "长度归一化：避免长文档仅仅因为字数多而得分虚高",
        "本系统使用 rank_bm25 库 + 中英文混合分词（单字 + 2/3-gram）",
    ], top=2.3, size=13)

    s = light_concept_slide(prs, "CONCEPT · BM25", "BM25 适用场景与示例")
    add_compare_columns(s,
        "BM25 擅长",
        ["「报销期限」「五个工作日」等固定术语", "条款编号：第三章、第 5 条", "数字、日期、专有名词", "员工使用制度原文提问"],
        "BM25 不擅长",
        ["「出差回来多久要交单？」（口语化）", "「住宿能报多少钱？」（同义替换）", "关键词完全不重叠的问题", "→ 需要向量检索补充"],
        top=1.3)
    add_concept_box(s, "分词策略 _tokenize()",
        "中文：单字 + 2-gram + 3-gram（如「知识库」→ 知/识/库/知识/识库/知识库）\n"
        "英文：保留完整单词（hybrid / search / rag）\n"
        "兼顾短词精确匹配和长词组召回", 0.5, 4.05, 9, 1.0)

    # ===== 向量检索 =====
    s = light_concept_slide(prs, "CONCEPT · Vector", "什么是向量检索？")
    add_bullets(s, [
        "步骤 1：用户问题 → embed_query() → 问题向量 q_vec",
        "步骤 2：与数据库中每个 Chunk.embedding 计算余弦相似度",
        "步骤 3：相似度越高 → 语义越接近 → 排名越靠前",
        "余弦相似度公式：cos(θ) = (A·B) / (|A|×|B|)，取值 0~1",
        "pgvector HNSW 索引：近似最近邻搜索，避免暴力遍历全部向量",
    ], top=1.3, size=13)
    add_concept_box(s, "示例",
        "问：「出差回来多久要交报销？」\n"
        "原文：「员工返程后，应在五个工作日内提交报销申请」\n"
        "→ 词语不完全相同，但向量相似度高 → 仍能召回", 0.5, 3.55, 9, 1.05, LIGHT_TEAL)

    # ===== Hybrid =====
    s = light_concept_slide(prs, "CONCEPT · Hybrid", "什么是 Hybrid（混合检索）？")
    add_concept_box(s, "定义",
        "Hybrid = BM25 关键词检索 + 向量语义检索 的融合\n"
        "同时利用「精确匹配」和「语义理解」两种能力",
        0.5, 1.25, 9, 0.75, LIGHT_TEAL)
    add_flow(s, ["用户问题", "BM25 打分", "向量打分", "融合排序", "TopK"], 2.15)
    add_bullets(s, [
        "企业制度特点：既有固定术语（BM25 强），也有口语提问（向量强）",
        "单独 BM25：「多久交单」可能匹配不到「五个工作日内提交」",
        "单独向量：可能漏掉精确的条款编号或数字",
        "Hybrid：两种分数加权融合 + 关键词覆盖率 + Rerank 重排",
    ], top=2.95, size=12)

    s = light_concept_slide(prs, "CONCEPT · Hybrid", "Hybrid 融合公式（本项目）")
    add_concept_box(s, "融合公式",
        "final = (0.82 - w) × BM25_norm + w × Vector + 0.18 × Cover\n"
        "w = 0.38（真实语义 Embedding）或 0.18（本地哈希降级）\n"
        "Cover = 问题与 Chunk 的关键词重合率",
        0.5, 1.3, 4.3, 1.35, WHITE)
    add_concept_box(s, "后续处理",
        "1. _rerank()：短语匹配加分 + GraphRAG 实体重叠加分\n"
        "2. 阈值过滤：低于 min_score 的 Chunk 不进入结果\n"
        "3. TopK 截取：最多返回 K 条（后端上限 20）\n"
        "4. 单文档最多 3 条，避免一篇长文挤占全部引用",
        5.0, 1.3, 4.5, 1.35, LIGHT_TEAL)
    add_compare_columns(s,
        "三种检索模式",
        ["hybrid：BM25 + 向量融合（默认）", "bm25：仅关键词匹配", "vector：仅语义相似度"],
        "前端切换",
        ["Segmented 控件选择模式", "searchMode 传给后端 retrieve()", "高级检索页可对比三种模式效果"],
        top=2.85)

    add_code_slide(prs, "代码讲解 · Hybrid 检索实现", "CODE · Hybrid",
        "backend/app/services/rag_service.py · retrieve()",
        """corpus_tokens = [_tokenize(c.content) for c in chunks]
bm25 = BM25Okapi(corpus_tokens)
bm25_scores = bm25.get_scores(_tokenize(question))
q_vec = await embed_query(question)
vector_scores = [_cosine(q_vec, c.embedding) for c in chunks]

# Hybrid 融合
vector_weight = 0.38 if embedding_semantic_enabled() else 0.18
overlap = len(q_tokens & chunk_tokens)
cover = overlap / len(q_tokens)
final = (0.82 - vector_weight) * bm_n + vector_weight * vec + 0.18 * cover

scored = _rerank(question, scored)
candidates = [r for r in scored if r["rerank_score"] >= threshold]
top = top[:max(1, min(top_k, 20))]""")

    # ===== TopK / RAG / LLM =====
    s = light_concept_slide(prs, "CONCEPT · TopK", "TopK、Rerank 与 LLM 生成")
    add_concept_box(s, "TopK", "最多返回 K 个相关 Chunk 作为 LLM 的「证据」\nTopK 小→聚焦快速  |  TopK 大→召回全面但可能引入噪声", 0.5, 1.25, 4.3, 1.0)
    add_concept_box(s, "Rerank 重排", "融合分数后二次排序\n+ 关键词覆盖率 + 短语完全匹配加分\n+ GraphRAG 实体重叠加分", 5.0, 1.25, 4.5, 1.0)
    add_concept_box(s, "LLM 生成", "将 TopK 个 Chunk 拼成 context\n→ 大模型基于证据生成回答\n→ 附带 citations 引用溯源", 0.5, 2.45, 4.3, 1.0)
    add_concept_box(s, "拒答机制", "无任何 Chunk 超过阈值\n→ 明确提示「未检索到相关内容」\n→ 不编造虚假答案（降低幻觉）", 5.0, 2.45, 4.5, 1.0)
    add_bullets(s, [
        "回答模式 default：通用自然语言问答  |  oa_policy：审批建议 + 条款 + 置信度",
        "流式接口 /query/stream：SSE 逐 token 返回，提升用户体验",
    ], top=3.65, size=12)

    add_code_slide(prs, "代码讲解 · 问答与回答模式", "CODE · Query",
        "backend/app/api/v1/endpoints/rag.py · query_rag / query_rag_stream",
        """# 检索 + 生成
retrieval = await retrieve(db, question, top_k=top_k, search_mode="hybrid")
context = "\\n\\n".join(f"[{c['rank']}] {item['content']}" for c, item in ...)

if response_format == "oa_policy":
    answer, structured = await _generate_oa_policy_answer(
        question, context, citations)  # 审批建议+条款+置信度
else:
    answer = await _generate_answer(question, context, citations)

# 无命中拒答
if not citations:
    return "未检索到与问题相关的内容，请换个问法或检查文档是否已入库。""")

    # ===== PART 3 演示流程 =====
    dark_title_slide(prs, "第三部分", "答辩演示流程")

    s = light_concept_slide(prs, "DEMO", "第 2–4 步 · 知识库与文档上传")
    add_flow(s, ["新建库", "选知识库", "上传 DOCX", "解析→分块→向量", "已入库"], 1.35)
    add_bullets(s, [
        "演示库：企业差旅制度知识库（分类：公司制度）",
        "上传：企业差旅报销管理制度.docx",
        "观察：处理状态=已入库、Chunk 数量 > 0",
        "点击「查看分块」：确认每个 Chunk 是完整制度语句",
    ], top=2.2, size=13)

    s = light_concept_slide(prs, "DEMO", "第 7 步 · Hybrid 智能问答演示")
    add_bullets(s, [
        "问题：「差旅报销的申请时间、住宿标准和票据要求是什么？」",
        "模式：Hybrid · TopK=5 · 通用问答",
        "观察：回答正文 + 引用来源 + 检索模式 + 置信度 + 耗时",
        "点击引用 → 查看文档分块 → 核验原文依据",
    ], top=1.3, size=14)
    add_quote(s, "答辩重点：强调回答有引用，不是模型凭空编造")

    s = light_concept_slide(prs, "DEMO", "第 8–13 步 · 进阶演示")
    add_bullets(s, [
        "TopK 对比：3 vs 8 → 观察引用数量变化",
        "OA 制度模式：输出审批建议 + 相关条款 + 置信度",
        "高级检索：只展示 Chunk + BM25/向量/Hybrid 分数，不调用 LLM",
        "对话历史：点击重放 → 重新执行检索（验证当前版本效果）",
        "无命中拒答：「公司团建预算上限？」→ 明确提示未检索到",
        "用户反馈：👍/👎 关联查询日志",
    ], top=1.3, size=13)

    # ===== PART 4 Browser =====
    dark_title_slide(prs, "第四部分", "浏览器 Agent")

    s = light_concept_slide(prs, "BROWSER", "Browser Agent 是什么？")
    add_concept_box(s, "定位", "RAG 只能回答已入库的内部文档\nBrowser Agent 获取外部公开网页信息，两者互补", 0.5, 1.25, 9, 0.7, LIGHT_TEAL)
    table = s.shapes.add_table(4, 3, Inches(0.5), Inches(2.15), Inches(9), Inches(2.0)).table
    for r, row in enumerate([
        ("模式", "能力", "LLM"),
        ("Search 搜索", "Bing 优先 + DDG 降级，返回标题/摘要/链接", "否"),
        ("Fetch 抓取", "httpx / Playwright 提取 URL 正文", "否"),
        ("Research 研究", "plan→search→fetch→synthesize 综合摘要", "是"),
    ]):
        for c, val in enumerate(row):
            cell = table.cell(r, c)
            cell.text = val
            for p in cell.text_frame.paragraphs:
                p.font.size = Pt(11)
                if r == 0:
                    p.font.bold = True
                    p.font.color.rgb = WHITE
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = TEAL

    s = light_concept_slide(prs, "BROWSER", "Browser 演示流程")
    add_flow(s, ["plan", "search", "fetch", "synthesize"], 1.35)
    add_bullets(s, [
        "搜索：「企业知识库 RAG Hybrid Search 最佳实践」",
        "抓取：从搜索结果选 URL → 提取正文预览",
        "研究：多来源综合分析 → 展示步骤时间线",
        "取消：长任务中途点击取消 → 状态变为已取消",
    ], top=2.2, size=13)

    s = light_concept_slide(prs, "BROWSER", "SSRF 安全：为什么需要 URL 校验？")
    add_bullets(s, [
        "Browser 由服务器发起 HTTP 请求，存在 SSRF（服务端请求伪造）风险",
        "攻击者可能输入 localhost / 127.0.0.1 / 192.168.x.x",
        "诱导后端访问：内部管理页、数据库、云元数据地址（169.254.169.254）",
        "本系统 validate_public_url()：拒绝本机/内网/保留 IP，仅允许公网 HTTP(S)",
    ], top=1.3, size=13)
    add_compare_columns(s, "拒绝", ["http://localhost", "http://127.0.0.1", "http://192.168.1.1"],
                        "允许", ["https://aws.amazon.com/...", "https://github.com/..."], top=3.15)

    add_code_slide(prs, "代码讲解 · URL 安全校验", "CODE · Browser",
        "backend/app/services/browser_fetcher.py · validate_public_url",
        """async def validate_public_url(url: str) -> str:
    if parsed.scheme not in {"http", "https"}:
        raise BrowserFetchError("仅支持 http/https 公网地址")
    if host == "localhost" or host.endswith(".localhost"):
        raise BrowserFetchError("不允许访问本机或内网地址")
    # DNS 解析后检查 IP 是否为公网
    addresses = await getaddrinfo(host, port)
    if any(not _is_public_ip(addr) for addr in addresses):
        raise BrowserFetchError("不允许访问本机、内网或云元数据地址")
    return value""")

    # ===== 总结 =====
    s = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(s, NAVY)
    t = s.shapes.add_textbox(Inches(0.55), Inches(0.35), Inches(9), Inches(0.7))
    t.text_frame.paragraphs[0].text = "总结"
    t.text_frame.paragraphs[0].font.size = Pt(32)
    t.text_frame.paragraphs[0].font.bold = True
    t.text_frame.paragraphs[0].font.color.rgb = WHITE
    add_bullets(s, [
        "RAG 全链路：上传 → Chunk → Embedding → Hybrid 检索 → 引用回答",
        "核心概念：Chunk 解决「查什么」、Embedding 解决「理解语义」",
        "BM25 + 向量 Hybrid 解决「精确 + 口语」两种提问方式",
        "Browser Agent：搜索/抓取/研究 + SSRF 安全防护",
        "与 AI 助手、工作流通过 TaskResult 契约联调",
    ], top=1.15, size=15, color=WHITE)

    s = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(s, NAVY)
    t = s.shapes.add_textbox(Inches(0.55), Inches(0.35), Inches(9), Inches(0.7))
    t.text_frame.paragraphs[0].text = "Q & A"
    t.text_frame.paragraphs[0].font.size = Pt(32)
    t.text_frame.paragraphs[0].font.bold = True
    t.text_frame.paragraphs[0].font.color.rgb = WHITE
    qa = [
        "为什么要分 Chunk？— 长文档无法精确检索，Chunk 是最小检索单元",
        "Embedding 和 BM25 区别？— 语义相似 vs 关键词匹配",
        "什么是 Hybrid？— 融合 BM25 + 向量，兼顾精确和口语",
        "如何保证不幻觉？— 引用溯源 + 无命中拒答",
        "Browser 如何防 SSRF？— validate_public_url 拦截内网地址",
    ]
    add_bullets(s, qa, top=1.05, size=13, color=WHITE)
    thanks = s.shapes.add_textbox(Inches(0.55), Inches(4.9), Inches(9), Inches(0.5))
    thanks.text_frame.paragraphs[0].text = "谢谢各位老师！"
    thanks.text_frame.paragraphs[0].font.size = Pt(28)
    thanks.text_frame.paragraphs[0].font.bold = True
    thanks.text_frame.paragraphs[0].font.color.rgb = MINT
    thanks.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER

    prs.save(str(OUT))
    print(f"Created: {OUT} ({len(prs.slides)} slides)")


if __name__ == "__main__":
    main()
