# 一、图片报错

# PPTAgent 项目全面审查报告

> 审查范围：代码逻辑（后端 `ppt_service.py`、`ppt.py`；前端 `PPT/index.tsx`、`pptDraft.ts`、`assistant.ts`）+ 已生成的 5 份 `.pptx` 样例文件。
> 审查时间：2026-08-23
> 状态：仅输出清单，暂未修改任何代码或文件。

---

## 一、问题清单

### 1. 内容错误

| # | 问题描述 | 所在位置 | 严重度 |
|---|---------|---------|--------|
| 1.1 | 多份已生成 PPT 的标题/要点为正则替换后的无意义单字（如 `t`、`a`、`b`、`c`、`x`、`y`）或极短词（`AI`、`test`、`sub`、`背景`、`谢谢`、`趋势`）。导致幻灯片内容空洞、不可读。 | `backend/generated/ppt_8d9fa0c4.pptx` 第 1-3 页；`ppt_a69f3b69.pptx` 第 1-3 页；`ppt_bdf00d8f.pptx` 第 1-3 页；`ppt_cc19dd49.pptx` 第 1-4 页 | 高 |
| 1.2 | 结尾页强制只取 `bullets[:3]`，导致原本 5 条要点中的 2 条被丢弃（如 DEMO 中“人机协同”与“谢谢 · 欢迎交流讨论”消失）。 | `backend/app/services/ppt_service.py` `_render_closing` 第 764 行；`ppt_c8823139.pptx` 第 8 页 | 高 |
| 1.3 | 内容页无正文（body）时最多只渲染 6 条 bullets，超过的要点被静默截断。用户输入 8 条要点时丢失 2 条。 | `backend/app/services/ppt_service.py` `_render_content` 第 675、702 行；`ppt_c8823139.pptx` 第 3、7 页 | 高 |
| 1.4 | 详细长文模式下正文 `body[:600]` 被硬截断，可能截断在句子中间，且未提示用户。 | `backend/app/services/ppt_service.py` `_render_content` 第 670 行 | 中 |
| 1.5 | 封面元信息只取 `bullets[:2]`，若用户填写了汇报人、日期、部门三条，第三条会丢失。 | `backend/app/services/ppt_service.py` `_render_cover` 第 506 行 | 中 |
| 1.6 | 输入内容未做最小长度校验：后端仅校验 `title.strip()` 非空，导致单字标题也能生成 PPT。 | `backend/app/api/v1/endpoints/ppt.py` `create_outline`、`generate_ppt` | 中 |
| 1.7 | LLM 提示词要求“不要 markdown 符号”，但无后处理校验；若模型返回带 markdown 的 bullets，会原样写入 PPT。 | `backend/app/services/ppt_service.py` `generate_outline` 第 225-234 行 | 低 |
| 1.8 | 降级模板 `_fallback_slides` 生成的内容过于通用（“第 X 部分 / 要点 X”），且无任何提示告知用户这是降级结果。 | `backend/app/services/ppt_service.py` `_fallback_slides`；`ppt.py` 降级分支 | 中 |

### 2. 排版错误

| # | 问题描述 | 所在位置 | 严重度 |
|---|---------|---------|--------|
| 2.1 | 文本框未做溢出检测与自动缩放：所有文本框设置 `word_wrap=True`、`auto_size=None`，长文本会直接被截断或溢出卡片边界。如结尾页 summary 长句、目录长条目、要点长 bullets 均存在溢出风险。 | `backend/app/services/ppt_service.py` `_add_textbox`；全部内容页、目录页、结尾页 | 高 |
| 2.2 | 内容页正文卡片高度计算 `max(1.8, 6.9 - body_top)`，当 bullets 较多时 `body_top` 增大，正文区域被极度压缩，可能出现 1.8 英寸高的正文框装不下 600 字。 | `backend/app/services/ppt_service.py` `_render_content` 第 655-661 行 | 高 |
| 2.3 | 内容页列表模式下 bullets 间距固定为 0.78 英寸，6 条要点总高度约 4.68 英寸，加上标题与装饰，底部容易贴近页脚；若内容稍长即溢出。 | `backend/app/services/ppt_service.py` `_render_content` 第 702-734 行 | 中 |
| 2.4 | 目录页条目文本框高度仅 0.55 英寸、16pt 字体，长条目（如 21 字）刚好塞满，更长内容必然垂直溢出。 | `backend/app/services/ppt_service.py` `_render_toc` 第 547、585-595 行；`ppt_c8823139.pptx` 第 2 页 | 中 |
| 2.5 | 图片嵌入使用固定宽高 4.5×5.4 英寸，不保持原图宽高比，可能拉伸/压缩变形。 | `backend/app/services/ppt_service.py` `_render_content` 第 736-744 行 | 中 |
| 2.6 | 图片区域右侧无内边距，且与左侧正文卡片间距仅 0.35 英寸，视觉上可能显得拥挤；图片说明文字缺失。 | `backend/app/services/ppt_service.py` `_render_content` 第 736-744 行 | 低 |
| 2.7 | 文本未设置页边距/内边距：正文直接贴到卡片边缘（如正文卡片内文本框与卡片四边几乎无留白），阅读舒适度差。 | `backend/app/services/ppt_service.py` `_render_content` 第 664-673 行 | 中 |
| 2.8 | 结尾页底部色带与页脚文字可能重叠：色带 `top=6.85, height=0.65`，页脚 `top=6.95, height=0.4`，两者垂直区域重叠 0.3 英寸。 | `backend/app/services/ppt_service.py` `_render_closing` + `_decorate_cover` | 中 |
| 2.9 | 封面标题字号 36pt 但文本框高度 1.6 英寸，仅够 2 行；若主题超过 25 字（约 1.5 行中文）会溢出。 | `backend/app/services/ppt_service.py` `_render_cover` 第 485-495 行 | 中 |
| 2.10 | 所有文本框字体仅通过 `run.font.name` 设置拉丁字体，未设置东亚字体（East Asian typeface），在 Windows 英文版 PowerPoint 上中文可能 fallback 为 SimSun 等导致版式变化。 | `backend/app/services/ppt_service.py` `_set_run_font` 第 272-276 行 | 中 |
| 2.11 | 前端放映 Modal 未继承 `SlideCanvasFit` 的紧凑参数，且未处理封面/目录/内容页的差异化展示，所有页统一按标题+正文/列表渲染，与编辑预览不一致。 | `frontend/src/pages/PPT/index.tsx` 第 1167-1194 行 | 中 |

### 3. 整体质量问题

| # | 问题描述 | 所在位置 | 严重度 |
|---|---------|---------|--------|
| 3.1 | 幻灯片结构被硬编码：第 2 页永远是目录、最后一页永远是结尾页，不判断用户实际内容。若用户最后一页是 Q&A 或数据页，会被错误渲染为“总结与展望”版式。 | `backend/app/services/ppt_service.py` `_is_toc`、`_is_closing` 第 790-799 行 | 高 |
| 3.2 | 前端预览与实际导出视觉风格不一致：预览区强制深色渐变底 + 白字，但“极简白”主题导出后是白底黑字，用户看到的和拿到的不一样。 | `frontend/src/pages/PPT/index.tsx` `slideCanvasBg` 第 367 行 | 高 |
| 3.3 | 模板系统不完整：前端展示了 5 种版式（标题页 / 要点列表 / 左右对比 / 数据图 / 总结页）与 4 套主题，但后端只实现了 cover/toc/content/closing 四套版式，且无图表、无比照、无数据图布局。 | 后端 `ppt_service.py`；前端 `LAYOUTS` 第 72 行 | 高 |
| 3.4 | 已生成样例中无任何配图（`ppt_images` 目录为空），自动配图链路未在常规生成流程中调用；用户需手动点“自动配图”才会触发，与“生成 PPT”按钮的预期不符。 | `backend/app/services/ppt_service.py` `illustrate_outline`；前端 `onExport` 未调用 `illustratePpt` | 高 |
| 3.5 | 前端“智能版式推荐”“图表推荐”“素材推荐”“AI 智能建议”均为占位 UI，点击无响应，影响产品完整性。 | `frontend/src/pages/PPT/index.tsx` 第 835-1041 行 | 中 |
| 3.6 | 主题色在部分组合下对比度不足：例如“商务灰”主题 `accent=#64748B` 与 `bg=#1E293B` 的对比度约 2.8:1，低于 WCAG 建议的 4.5:1。 | `backend/app/services/ppt_service.py` `THEMES` 第 50-60 行 | 中 |
| 3.7 | Emoji 图标使用系统字体 `Segoe UI Emoji`，在 macOS / Linux / 旧版 Windows 上可能显示为方框或不同风格，破坏视觉一致性。 | `backend/app/services/ppt_service.py` `_add_icon_badge`、`ICON_CYCLE` 第 81-82 行 | 中 |
| 3.8 | 生成的 `.pptx` 文件缺少文档属性（标题、作者、主题），不利于归档与搜索。 | `backend/app/services/ppt_service.py` `build_ppt_from_outline` | 低 |
| 3.9 | 图片版权/来源未在 PPT 中展示，仅保存在接口返回的 JSON 里；使用公开图库时存在合规隐患。 | `backend/app/services/ppt_service.py` `_illustrate_one_slide` | 中 |
| 3.10 | 生成文件保存路径是相对目录 `generated/`，依赖运行时工作目录；在容器化或不同启动方式下可能写入错误位置。 | `backend/app/services/ppt_service.py` `build_ppt_from_outline` 第 807 行；`upload_ppt_artifact` 第 1570 行 | 中 |
| 3.11 | 文件未做定期清理，`generated/` 与 `generated/ppt_images/` 会无限增长。 | `backend/app/services/ppt_service.py` 生成逻辑 | 低 |
| 3.12 | 前端页面数 `InputNumber` 限制为 3-20，但后端允许 1-30，前后端校验不一致。 | `frontend/src/pages/PPT/index.tsx` 第 739 行；`ppt.py` 第 29 行 | 低 |
| 3.13 | 导出时 `pages = max(len(slides), body.pages)` 会导致传入 outline 时以 outline 的实际页数为准，但用户在前端设置的 pages 反而被忽略，可能造成预期不符。 | `backend/app/api/v1/endpoints/ppt.py` `generate_ppt` 第 213 行 | 中 |
| 3.14 | 后端未对 `outline.slides` 的字段类型做严格校验，恶意或异常 JSON 可能导致渲染失败或生成空白页。 | `backend/app/services/ppt_service.py` `_normalize_slides` | 中 |
| 3.15 | 降级流程返回的 `warning` 在前端仅通过 `data.warning` 提示，但 `generate_ppt` 降级分支未返回 `warning`，用户不知道已使用降级大纲。 | `backend/app/api/v1/endpoints/ppt.py` `generate_ppt` 第 194-204 行 | 中 |

---

## 二、解决清单（按优先级排序）

### P0 - 严重程度高，必须优先修复

| # | 对应问题 | 解决思路 | 预期效果 |
|---|---------|---------|---------|
| S1 | 1.1、1.6 | 在后端 `OutlineRequest` 与 `GenerateRequest` 中增加标题/要点最小长度校验（如标题 ≥ 4 字、单条 bullet ≥ 4 字）；前端输入框同步做实时提示。 | 杜绝无意义单字内容进入生成流程。 |
| S2 | 1.2、1.3 | 修改渲染逻辑：结尾页应展示全部 bullets 或允许换行/滚动/自动分栏；内容页无 body 时按内容密度动态调整字号/行距，或新增“多列”布局，确保 ≥8 条要点可完整展示。 | 不再静默丢弃用户内容。 |
| S3 | 2.1、2.2、2.3 | 引入文本溢出检测与响应式布局：生成后通过 `python-pptx` 估算文本高度，若超出文本框则自动缩小字号（最小 11pt）或自动换行/分栏；正文卡片高度改为按剩余空间动态分配，并设置最小高度。 | 显著降低导出后文字被截断的概率。 |
| S4 | 3.1 | 取消“第 2 页必为目录、最后一页必为结尾页”的硬编码；改为基于标题关键词 + 用户配置判断版式，并允许前端指定每页 layout。 | 结构更符合用户实际大纲。 |
| S5 | 3.2 | 前端预览区按所选主题渲染真实配色：极简白预览用白底深色字，深色主题用深底白字；确保预览与导出视觉一致。 | 用户所见即所得。 |
| S6 | 3.3 | 补齐后端版式：实现“左右对比”“数据图”“总结页”等布局；前端点击版式推荐时调用后端重新渲染当前页。 | 版式推荐从占位变为可用。 |
| S7 | 3.4 | 在 `generate_ppt` 流程中默认先调用 `illustrate_outline` 为内容页配图（可开关），或在前端导出时自动配图；配图失败仍可用本地插画兜底。 | 常规导出的 PPT 自带配图，不再全部纯文字。 |

### P1 - 严重度中，建议第二轮修复

| # | 对应问题 | 解决思路 | 预期效果 |
|---|---------|---------|---------|
| S8 | 1.4 | 详细长文模式不再硬截断 600 字，而是按页面空间选择展示策略：空间不足时拆分为两页或自动缩小字号，并保留完整正文在演讲备注中。 | 正文信息完整保留。 |
| S9 | 1.5 | 封面 meta 区域改为自动换行的多行文本框，支持展示全部 bullets；或改为页脚式信息条。 | 汇报人/日期/部门信息不丢失。 |
| S10 | 1.8、3.15 | 降级模板内容需更贴近主题（可从标题提取关键词生成 bullets），并在前后端均返回明确 `warning`，让用户知道发生了降级。 | 降级结果可用性提升。 |
| S11 | 2.4 | 目录页条目改为可自动换行的文本框（`auto_size` 或手动分行），卡片高度随内容自适应；超长条目缩小字号。 | 目录长标题不再溢出。 |
| S12 | 2.5 | 图片嵌入时保持原图宽高比：计算目标宽度 4.5 英寸对应的等比高度，或限制最大高度 5.4 英寸后等比缩放。 | 图片不再拉伸变形。 |
| S13 | 2.7、2.9 | 为卡片文本框设置内部边距（margin）；封面标题框高度随内容自适应或采用动态字号。 | 排版更疏朗、专业。 |
| S14 | 2.8 | 结尾页底部装饰条高度降低或位置上移，与页脚文字留出安全距离；或移除结尾页底部色带。 | 避免页脚与装饰重叠。 |
| S15 | 2.10 | 通过 `pptx.oxml` 设置东亚字体（ea）为 Microsoft YaHei，拉丁字体（latin）保持一致。 | 跨平台中文显示稳定。 |
| S16 | 3.6 | 重新校验收敛色对比度，调整“商务灰”与“专业商务”的强调色，确保与背景对比度 ≥ 4.5:1。 | 提升可读性与无障碍性。 |
| S17 | 3.7 | 用 SVG 图标替换 Emoji；按主题色统一渲染，避免跨平台字体差异。 | 视觉风格统一、专业。 |
| S18 | 3.9 | 在 PPT 最后一页或每页图片附近添加来源说明文本框（如“图片来源：Wikimedia”），将 `attribution`/`landing` 写入备注或隐藏幻灯片。 | 满足版权合规要求。 |
| S19 | 3.10 | 使用项目配置的 `safe_generated_path` 或绝对路径写入生成目录；确保容器内外路径一致。 | 文件写入位置稳定可靠。 |
| S20 | 3.13 | 导出时若用户显式传入 `pages`，优先按 `pages` 截断/补充幻灯片；若 outline 更详细，则提示用户页数已被覆盖。 | 用户预期与输出一致。 |
| S21 | 3.14 | 在 `_normalize_slides` 中对每个 slide 做 schema 校验：title 必须为字符串、bullets 必须为字符串列表、page 必须为整数；异常时给出明确警告。 | 异常输入不会导致崩溃或空白页。 |

### P2 - 严重度低，可作为优化项

| # | 对应问题 | 解决思路 | 预期效果 |
|---|---------|---------|---------|
| S22 | 1.7 | 在 `_slide_bullets` 与 `_slide_body` 中增加 markdown 符号清洗（如 `^[-*·•#\s]+`）。 | 杜绝 markdown 污染内容。 |
| S23 | 2.6、2.11 | 图片区域增加 8-12px 圆角与内边距；放映 Modal 复用编辑区的 `SlideCanvasFit` 与分类型渲染逻辑。 | 预览与放映体验一致。 |
| S24 | 3.5 | 为“智能版式推荐”“图表推荐”“AI 智能建议”绑定真实后端能力；短期可隐藏占位按钮，避免误导。 | 减少无效交互与期望落差。 |
| S25 | 3.8 | 导出时写入 `prs.core_properties.title/subject/author/keywords`。 | PPT 元信息完整。 |
| S26 | 3.11 | 增加定时任务或生成时清理超过 7 天的旧文件；或在下载后自动归档。 | 避免磁盘无限增长。 |
| S27 | 3.12 | 统一前后端页数上限为 20 或 30，并在前端提示合理页数。 | 前后端一致。 |
| S28 | 通用 | 增加端到端生成测试：用典型大纲生成 PPT，断言每页文本完整、无截断、图片存在、文件可打开。 | 防止回归。 |

---

## 三、附：已检样例文件清单

| 文件名 | 页数 | 关键问题 |
|--------|------|---------|
| `ppt_8d9fa0c4.pptx` | 3 | 标题为单字 `t`、`a`、`b`、`c`；第 3 页被误判为结尾页 |
| `ppt_a69f3b69.pptx` | 3 | 标题为单字 `t`、`a`、`x`；内容页仅剩 1 条要点 |
| `ppt_bdf00d8f.pptx` | 3 | 标题 `AI`、`test`、`a`、`x`、`y`；最后一页误判为结尾页 |
| `ppt_c8823139.pptx` | 8 | 结构相对完整，但结尾页丢失 2 条要点、内容页丢失部分 bullets、全篇无配图 |
| `ppt_cc19dd49.pptx` | 4 | 标题 `测试备注`/`sub`/`a`；第 3 页内容仅剩 `趋势`；第 4 页误判为结尾页已修复自动配图失败问题。 |
