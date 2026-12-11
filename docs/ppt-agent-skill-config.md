# PPT Agent 技能配置方案

> 目标：基于 WorkBuddy「幻灯灯」PPT 制作专家的工作流，为现有 AI Agent 自动化办公平台中的 PPTAgent 设计一套可落地、可复用、可评估的技能配置方案，覆盖从输入解析到生成后质量评估的全链路。

---

## 一、总体设计原则

1. **逻辑先于视觉**：先生成合理的内容结构与故事线，再渲染版式。
2. **一页一主题**：每页幻灯片只表达一个核心观点，标题即结论。
3. **可编辑优先**：生成的 `.pptx` 文字、图表、形状均为原生可编辑对象，避免全部转图。
4. **所见即所得**：前端预览风格与后端导出风格保持一致。
5. **质量可量化**：每个输出阶段都有明确的验收检查点，未达标则触发降级或重试。
6. **以标杆为下限**：以 `backend/templates/generate_template.pptx` 为 PPT Agent 最低质量标杆，所有输出不得低于该文件的内容、视觉与排版水准。详见 `docs/ppt-quality-benchmark.md`。

---

## 一（附）、标杆示例：generate_template.pptx

> 文件：`backend/templates/generate_template.pptx`  
> 主题：AI 大模型在企业数字化转型中的应用与实践  
> 页数：8 页  
> 风格：科技蓝深色 / 16:9 / Microsoft YaHei

该模板具备以下标杆特征，所有新生成 PPT 必须对齐或超越：

- **Action Title**：每页标题均为结论式，如「背景与趋势：大模型进入规模化生产阶段」。
- **卡片化版式**：内容页使用圆角卡片，顶部色条区分模块，内边距充足。
- **原生图表**：趋势页使用可编辑原生柱状图，配色符合主题。
- **演讲备注**：8 页全部写入结构化 notes（目标→钩子→论点→过渡）。
- **无截断**：结尾页完整展示 4 条核心结论，未做静默裁剪。
- **可编辑性**：文字、图表、形状均为原生对象，文档属性完整。

完整设计 tokens、验收检查表与落地要求见 `docs/ppt-quality-benchmark.md`。

---

## 二、技能模块架构

```
用户输入（主题/参考文本/页数/风格/目的/受众）
        │
        ▼
┌─────────────────┐
│ 1. 输入解析技能   │  → 清洗、分块、提取约束、识别意图
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│ 2. 大纲设计技能   │  → 生成 Action Title 结构、要点、详细正文、演讲备注
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│ 3. 风格选择技能   │  → 匹配主题色、字体、背景、装饰规则
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│ 4. 布局优化技能   │  → 根据内容密度选择版式、计算字号、防止溢出
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│ 5. 图表与多媒体技能│  → 数据可视化、图片搜索/生成、图标替换、版权标注
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│ 6. 演讲备注技能   │  → 每页生成演讲脚本与过渡话术
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│ 7. 质量评估技能   │  → 内容、排版、风格、可编辑性检查与评分
└─────────────────┘
```

---

## 三、核心技能模块详细设计

### 模块 1：输入解析技能（Input Parsing Skill）

**职责**：把用户的自然语言请求、参考文档、历史对话转化为结构化、无歧义的生成参数。

#### 输入字段

| 字段名 | 类型 | 必填 | 约束 | 说明 |
|--------|------|------|------|------|
| `title` | string | 是 | 4-120 字符 | PPT 主标题 |
| `pages` | int | 否 | 3-30，默认 8 | 目标页数 |
| `style` | string | 否 | 枚举：科技蓝/极简白/商务灰/专业商务 | 视觉风格 |
| `purpose` | string | 否 | 枚举：汇报/路演/培训/演讲/内部总结 | 使用场景 |
| `audience` | string | 否 | - | 受众描述 |
| `reference_text` | string | 否 | ≤8000 字符 | 参考正文/数据/材料 |
| `detail_level` | string | 否 | brief/detailed，默认 detailed | 是否生成每页详细正文 |
| `must_include` | list[string] | 否 | 每项 ≤200 字符 | 必须包含的要点或章节 |
| `avoid` | list[string] | 否 | - | 需要避免的内容 |

#### 处理流程

1. **文本清洗**：去除 markdown 控制符、多余空格、零宽字符。
2. **意图识别**：判断用户是「从零生成」「基于参考生成」还是「扩写/精简已有大纲」。
3. **参数补全**：缺失的 `style`、`purpose`、`audience` 由 LLM 根据标题推断。
4. **约束提取**：从参考文本中抽取关键数据、时间线、对比维度、必须包含章节。
5. **输出校验**：标题长度 ≥4 字符；`pages` 在合法范围；`must_include` 不重复。

#### Prompt 模板

```text
你是一名 PPT 输入解析专家。请根据用户请求与参考材料，输出结构化的 PPT 生成参数。

【输入】
用户请求：{user_request}
参考材料：{reference_text}

【处理规则】
1. 提取明确的参数：title、pages、style、purpose、audience。
2. 若用户未指定 style/purpose/audience，根据 title 和 reference_text 推断。
3. must_include 只能来自用户明确提到“必须包含”“重点讲”“不要忘记”的内容。
4. 清洗 reference_text：去除 markdown 标记，合并换行，保留段落结构。
5. 校验 title 长度是否在 4-120 字符之间，否则给出 error 与修正建议。

【输出格式】严格 JSON，不要任何解释：
{
  "title": "string",
  "pages": 8,
  "style": "科技蓝",
  "purpose": "汇报",
  "audience": "企业管理层",
  "reference_text_cleaned": "string",
  "must_include": ["string"],
  "avoid": ["string"],
  "detail_level": "detailed",
  "error": null
}
```

---

### 模块 2：内容大纲设计技能（Outline Design Skill）

**职责**：把解析后的输入转化为符合「金字塔原理」的幻灯片大纲，每页包含 Action Title、要点、详细正文、演讲备注。

#### 输出结构

```json
{
  "title": "AI 大模型在企业数字化转型中的应用与实践",
  "subtitle": "驱动智能创新，加速业务增长",
  "style": "科技蓝",
  "slides": [
    {
      "page": 1,
      "kind": "cover",
      "title": "AI 大模型在企业数字化转型中的应用与实践",
      "bullets": ["汇报人：Admin", "2026 / 08 / 21"],
      "notes": "开场 30 秒：点题 + 预告三部分结构。"
    },
    {
      "page": 2,
      "kind": "toc",
      "title": "目录 CONTENTS",
      "bullets": ["背景与趋势", "核心应用场景", "技术架构路径", "落地实施方法"],
      "notes": "快速过目录，让观众建立心理地图。"
    },
    {
      "page": 3,
      "kind": "content",
      "title": "背景与趋势：大模型进入规模化生产阶段",
      "bullets": [
        "知识检索效率提升 3×",
        "流程处理成本下降 40%",
        "24/7 智能服务在线覆盖"
      ],
      "content": "详细论述：大模型已从 Demo 走向可审计、可治理的生产系统……",
      "notes": "用 2 个业务数据建立可信度。"
    },
    {
      "page": 8,
      "kind": "closing",
      "title": "总结与展望",
      "bullets": ["从工具到生产力系统", "场景驱动，治理先行", "谢谢 · 欢迎交流"],
      "notes": "30 秒收束，给出下一步行动。"
    }
  ]
}
```

#### 字段约束

| 字段 | 约束 |
|------|------|
| `title` | 每页 ≤40 字符，避免换行 |
| `bullets` | 每页 3-8 条，单条 ≤80 字符；封面 ≤3 条 |
| `content` | 详细正文 120-280 字符/页，仅 `detail_level=detailed` 时生成 |
| `notes` | ≤500 字符 |
| `kind` | 由系统推断 + 用户确认，不可全部硬编码 |

#### 处理流程

1. **故事线设计**：根据 `purpose` 选择叙事结构：
   - 汇报：`背景 → 问题 → 方案 → 成果 → 下一步`
   - 路演：`问题 → 解决方案 → 市场 → 产品 → 商业模式 → 团队 → 融资`
   - 培训：`目标 → 概念 → 案例 → 演练 → 总结`
2. **页数分配**：按 `pages` 均分章节，封面 1 页、目录 1 页、总结 1 页、正文页 = pages - 3。
3. **Action Title**：每页标题必须是结论，而非名词短语。例如：
   - ❌ "背景与趋势"
   - ✅ "背景与趋势：大模型进入规模化生产阶段"
4. **数据校验**：所有百分比、倍数、时间必须有来源或标注为「示例数据」。
5. **去重与合并**：合并重复要点；若 `must_include` 未自然融入，单独成页或在对应章节显式列出。

#### Prompt 模板

```text
你是一名企业级 PPT 大纲设计专家。请根据以下输入设计一套逻辑清晰、信息密度适中的 PPT 大纲。

【输入参数】
{parsed_input_json}

【叙事结构】
{selected_story_arc}

【输出要求】
1. 每页标题必须是 Action Title（结论在前，不超过 40 字）。
2. bullets 每条不超过 80 字，总数 3-8 条；封面不超过 3 条。
3. 若 detail_level=detailed，为每页生成 120-280 字的详细正文（content）。
4. 为每页生成 50-200 字的演讲备注（notes）。
5. 数据必须准确，无来源的数据标注「示例」。
6. 第 1 页 kind=cover，第 2 页 kind=toc，最后一页 kind=closing，其余 kind=content。
7. 必须包含用户指定的 must_include 内容。
8. 输出不得低于 `generate_template.pptx` 标杆：Action Title、卡片化布局、原生图表、结构化备注、无截断、可编辑。

【输出格式】严格 JSON：
{
  "title": "string",
  "subtitle": "string",
  "slides": [
    {
      "page": 1,
      "kind": "cover",
      "title": "string",
      "bullets": ["string"],
      "content": "string",
      "notes": "string"
    }
  ]
}
```

---

### 模块 3：视觉风格选择技能（Visual Style Skill）

**职责**：根据 `style`、`purpose`、`audience` 输出统一的设计 token，供后端渲染与前端预览共用。

#### 主题配置（Design Tokens）

| 主题 | 背景 | 卡片 | 强调色 | 标题字色 | 正文字色 | 用途 |
|------|------|------|--------|----------|----------|------|
| 科技蓝 | #0B1220 | #16223A | #246BFE | #FFFFFF | #E8F0FA | 科技、AI、产品发布 |
| 极简白 | #F8FAFC | #F1F5F9 | #246BFE | #0F172A | #1E293B | 商务汇报、方案 |
| 商务灰 | #1E293B | #334155 | #64748B | #FFFFFF | #E8F0FA | 严肃、金融、内部总结 |
| 专业商务 | #FFFFFF | #F8FAFC | #1F4E79 | #0F172A | #334155 | 传统行业、政府汇报 |

#### 字体规范

| 用途 | 字体 | 字号 | 字重 |
|------|------|------|------|
| 封面主标题 | Microsoft YaHei + 东亚 YaHei | 36-44pt | Bold |
| 封面副标题 | Microsoft YaHei | 18-22pt | Regular |
| 内容页标题 | Microsoft YaHei | 26-30pt | Bold |
| 正文要点 | Microsoft YaHei | 16-20pt | Regular |
| 目录条目 | Microsoft YaHei | 15-17pt | Medium |
| 页脚/来源 | Microsoft YaHei | 10-12pt | Regular |

#### 规则

1. **对比度**：正文与背景对比度 ≥ 4.5:1；标题 ≥ 3:1。
2. **主色 ≤3 个**：背景色、主文字色、强调色；辅助色 ≤2 个。
3. **图标统一**：使用 SVG 图标，按主题色填充，禁用系统 Emoji。

---

### 模块 4：页面布局优化技能（Layout Optimization Skill）

**职责**：根据每页内容密度、类型、配图情况，选择合适版式并计算安全尺寸，防止溢出。

#### 版式库

| 版式 | kind | 触发条件 | 容量 |
|------|------|----------|------|
| 标题页 | cover | 第 1 页 | 标题 ≤40 字，副标题 ≤60 字，meta ≤3 行 |
| 目录页 | toc | kind=toc | 条目 4-8 条，单条 ≤80 字 |
| 要点列表 | content-list | bullets ≤6，无 body | 单页最多 6 条要点 |
| 要点+正文 | content-body | body 存在 | 3 条要点 + 1 段 120-280 字正文 |
| 左右对比 | content-split | bullets 分为两类或有对比关系 | 左侧 3-4 条，右侧 3-4 条 |
| 数据图 | content-chart | 含可量化数据 | 1 个图表 + 2-3 条解读 |
| 图文页 | content-media | 有配图 | 左侧文字占 60%，右侧图片占 34% |
| 总结页 | closing | kind=closing | 标题 + 3-5 条结论 + 结束语 |

#### 溢出防控规则

1. **字号阶梯**：内容密度高时自动降级字号。
   - 密度 ≤4：标题 30pt，要点 18pt
   - 密度 5-6：标题 26pt，要点 16pt
   - 密度 7-8：标题 22pt，要点 14pt
   - 密度 >8：触发分栏或拆页
2. **文本框安全高度**：实际内容高度 > 文本框高度 × 0.9 时，触发自动缩小字号（最小 11pt）或报错。
3. **行距**：中文行距 1.35-1.5 倍；西文 1.2 倍。
4. **内边距**：卡片内文字与卡片边缘 ≥8px（约 0.08 英寸）。

#### 处理流程

```python
def select_layout(slide):
    if slide["kind"] == "cover": return "cover"
    if slide["kind"] == "toc": return "toc"
    if slide["kind"] == "closing": return "closing"
    if has_chart_data(slide): return "content-chart"
    if slide.get("image"): return "content-media"
    if len(slide.get("bullets", [])) > 6: return "content-split"
    if slide.get("content"): return "content-body"
    return "content-list"
```

---

### 模块 5：图表与多媒体插入技能（Chart & Media Skill）

**职责**：把数据转化为图表，为内容页匹配合适图片/图标，并处理版权与可编辑性。

#### 5.1 数据图表

**支持类型**：柱状图、折线图、饼图（≤6 片）、条形图、雷达图。

**规则**：
- 饼图切片按从大到小顺时针排列。
- 柱状图按数值排序（时间序列除外）。
- 折线图最多 4 条线，每条线使用主题色区分。
- 所有图表在 PPT 中为原生 `Chart` 对象，可二次编辑。

**输入格式**：

```json
{
  "chart": {
    "type": "bar",
    "title": "2024-2026 流程处理成本变化",
    "categories": ["2024", "2025", "2026"],
    "series": [
      {"name": "人工处理", "values": [100, 85, 60]},
      {"name": "AI 辅助", "values": [20, 35, 55]}
    ]
  }
}
```

#### 5.2 图片

**优先级**：
1. 用户上传图片（最高优先级）。
2. 公开图库搜索（Unsplash/Wikimedia/Pexels）。
3. AI 生成图片（兜底）。
4. 主题色块/几何图形（最终兜底）。

**规则**：
- 所有图片保持原始宽高比。
- 图片区域最大 4.5×5.4 英寸，等比缩放后居中。
- 在备注或页面角落标注图片来源与授权信息。
- 封面/目录/总结页原则上不配图。

#### 5.3 图标

- 使用 SVG 图标库（如 Lucide、Heroicons）。
- 按主题色填充，尺寸 24-48px。
- 每个内容页标题前可配一个语义化图标。

---

### 模块 6：演讲备注生成技能（Speaker Notes Skill）

**职责**：为每页幻灯片生成结构化的演讲脚本，帮助演讲者讲好故事。

#### 备注模板

```text
【本页目标】让观众理解/认同/行动……
【开场钩子】用 1 句话引入本页。
【核心论点】2-3 句话展开标题与要点。
【案例/数据】如有数据，补充来源与含义。
【过渡到下页】1 句话自然衔接。
```

#### 约束

- 每页备注 80-300 字。
- 不要重复 bullet 文字，而是解释与延伸。
- 数据页备注必须说明数据来源与业务含义。

---

### 模块 7：质量评估技能（Quality Assurance Skill）

**职责**：生成后对 PPT 进行自动化检查，输出评分与问题列表。

#### 评估维度

| 维度 | 权重 | 检查项 |
|------|------|--------|
| 内容 | 30% | 无错别字、数据可溯源、逻辑连贯、无重复、无缺失 |
| 排版 | 25% | 无文本溢出、元素对齐、间距一致、字号规范 |
| 视觉 | 20% | 风格统一、对比度合格、图标一致、图片无变形 |
| 结构 | 15% | 页序合理、版式匹配、Action Title 有效 |
| 可编辑性 | 10% | 文字为文本框、图表为原生、文件可正常打开 |

#### 自动化检查清单

```python
qa_checks = [
    ("title_length", lambda s: 4 <= len(s["title"]) <= 120),
    ("bullet_count", lambda s: 3 <= len(s.get("bullets", [])) <= 8),
    ("no_empty_bullets", lambda s: all(len(b.strip()) >= 4 for b in s.get("bullets", []))),
    ("text_overflow", lambda prs: estimate_overflow(prs) == 0),
    ("contrast_ratio", lambda prs: min_contrast_ratio(prs) >= 4.5),
    ("image_attribution", lambda prs: all_images_have_source(prs)),
    ("file_valid", lambda path: Presentation(str(path)) is not None),
]
```

#### 评分标准（以标杆为基准）

- ≥90 分：达到标杆水平，可直接交付。
- 85-89 分：接近标杆，建议微调后交付。
- 75-84 分：低于标杆，必须修复标注问题。
- 60-74 分：合格但质量不足，退回重生成。
- <60 分：不合格，退回重生成。

**强制红线**：任何输出若未通过 `docs/ppt-quality-benchmark.md` 中标记为【强制】的验收项，或 QA 评分 <85 分，均不得交付给用户。

---

## 四、参数约束总表

| 参数 | 类型 | 默认值 | 最小 | 最大 | 说明 |
|------|------|--------|------|------|------|
| title | string | - | 4 字符 | 120 字符 | 主标题 |
| subtitle | string | - | 0 | 120 字符 | 副标题 |
| pages | int | 8 | 3 | 30 | 目标页数 |
| style | enum | 科技蓝 | - | - | 四选一 |
| detail_level | enum | detailed | - | - | brief/detailed |
| reference_text | string | "" | 0 | 8000 字符 | 参考材料 |
| bullets_per_slide | int | 5 | 3 | 8 | 每页要点数 |
| max_bullet_length | int | 80 | 20 | 150 | 单条要点最大字符 |
| body_length | int | 200 | 120 | 280 | 详细正文字数 |
| notes_length | int | 150 | 50 | 500 | 演讲备注字数 |

---

## 五、与现有项目的集成建议

### 5.1 后端改造点

1. **输入校验层**：在 `ppt.py` 的 `OutlineRequest` / `GenerateRequest` 中增加最小长度校验。
2. **技能路由**：在 `ppt_service.py` 中按模块拆分函数，每个技能独立可测试。
3. **版式系统**：新增 `layout_selector.py`，替代现有的 `_is_toc` / `_is_closing` 硬编码。
4. **溢出检测**：生成 PPTX 后调用 `python-pptx` 估算每页文本高度，超阈值则触发降级。
5. **图表生成**：封装 `chart_builder.py`，原生插入 `pptx.chart`。
6. **图片版权**：在图片旁或备注中写入 `attribution` 字段。

### 5.2 前端改造点

1. **预览风格同步**：根据所选主题实时切换预览区背景与文字色。
2. **版式推荐可用**：点击版式推荐时调用后端重新渲染当前页。
3. **图表配置面板**：为数据页提供图表类型、数据、标题配置 UI。
4. **质量评分展示**：导出后展示 QA 评分与问题列表。

### 5.3 文件结构建议

```
backend/app/services/ppt/
├── __init__.py
├── agent.py              # 技能编排入口
├── input_parser.py       # 模块 1
├── outline_designer.py   # 模块 2
├── style_selector.py     # 模块 3
├── layout_optimizer.py   # 模块 4
├── chart_media_skill.py  # 模块 5
├── notes_generator.py    # 模块 6
├── quality_assurance.py  # 模块 7
├── renderer.py           # 实际绘制 PPTX
└── prompts/
    ├── parse_input.txt
    ├── design_outline.txt
    ├── generate_notes.txt
    └── qa_check.txt
```

---

## 六、最小可用改进路径（MVP）

如果一次性实施全部模块成本过高，建议按以下顺序分 3 个迭代：

### 迭代 1：内容不出错（1-2 天）
- 输入校验 + 降级提示。
- 修复内容截断（结尾页、内容页展示全部 bullets）。
- 修复结构硬编码（基于 kind 而非页码）。

### 迭代 2：排版不溢出（2-3 天）
- 文本溢出检测 + 自动缩小字号。
- 东亚字体设置。
- 目录页换行自适应。
- 图片等比缩放。

### 迭代 3：视觉与智能（3-5 天）
- 预览/导出风格一致。
- 实现版式推荐（split/chart/media）。
- 自动配图接入常规生成。
- SVG 图标替换 Emoji。
- 质量评估报告。

---

## 七、Prompt 模板快速索引

| 模块 | Prompt 文件建议 | 核心要求 |
|------|----------------|----------|
| 输入解析 | `prompts/parse_input.txt` | 输出结构化参数 + 错误提示 |
| 大纲设计 | `prompts/design_outline.txt` | Action Title、3-8 条要点、备注 |
| 风格选择 | `prompts/select_style.txt` | 根据场景推荐主题与字体 |
| 布局优化 | `prompts/select_layout.txt` | 根据内容密度选择版式 |
| 图表生成 | `prompts/design_chart.txt` | 输出 chart JSON |
| 备注生成 | `prompts/generate_notes.txt` | 目标→钩子→论点→过渡 |
| 质量评估 | `prompts/qa_assess.txt` | 按维度评分并列出问题 |

---

## 八、质量评估检查表（最终交付前使用）

- [ ] 每页标题 ≥4 字符且为结论式 Action Title。
- [ ] 每页 bullets 3-8 条，单条 ≥4 字符。
- [ ] 无文本溢出（通过 python-pptx 估算）。
- [ ] 字体已同时设置 Latin 与 East Asian。
- [ ] 图片保持宽高比且有版权来源。
- [ ] 主题色对比度 ≥4.5:1。
- [ ] 封面、目录、总结页版式正确。
- [ ] 演讲备注已写入每页 notes 窗格。
- [ ] 文件可在 PowerPoint / WPS 中正常打开并编辑。
- [ ] 输出达到 `generate_template.pptx` 标杆水准（内容、视觉、排版、可编辑性）。
- [ ] QA 评分 ≥85 分，且所有【强制】项全部通过。
