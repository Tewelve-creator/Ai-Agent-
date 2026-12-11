# 工作流 & 多 Agent — 演示测试文件包

> 用于答辩、UAT、本地联调。生成时间见 `manifest.json`。

---

## 一、文件清单

### 01-邮件-eml（邮件页 → 导入 .eml）

| 文件 | 适用场景 | 对应模块 |
|------|---------|---------|
| `01-询价-标准版30席.eml` | **多 Agent 询价协同**、定价工作流模板 | 多 Agent + 工作流 |
| `02-UAT上线准入确认.eml` | **合规模板**、制度 RAG、人工审核 | 工作流 |
| `03-通用客户咨询.eml` | **智能邮件处理**（default RAG） | 工作流 |
| `04-产品报价FAQ咨询.eml` | **定价/产品咨询**模板（pricing RAG） | 工作流 |

**用法**：邮件页 → 导入 .eml → 选中邮件 → 「智能处理」

---

### 02-知识库（RAG 页 → 新建知识库 → 上传文档）

| 文件夹 | kb_scope | 工作流模板 |
|--------|----------|-----------|
| `02-知识库-报价-pricing` | `pricing` | 定价/产品咨询回复 |
| `02-知识库-制度-policy` | `policy` | 对外回复合规审核 |
| `02-知识库-通用-default` | `default` | 智能邮件处理流程 |

**用法**：
1. RAG 页 → 新建知识库（名称含「报价」「制度」等便于 kb_scope 匹配）
2. 上传对应文件夹内 `.txt` 文件
3. 或运行后端脚本一键入库：`python scripts/seed_pricing_kb.py`

---

### 03-Excel表格（Excel 页 → 上传）

| 文件 | 适用场景 |
|------|---------|
| `销售库存_202608_询价演示.xlsx` | **多 Agent 询价**（核对华东库存/业绩） |
| `区域销售签约统计_2026Q3.xlsx` | 通用 Excel Agent / 销售汇报演示 |

**用法**：
- 多 Agent：上传后复制 `file_id`，或点「准备询价演示」自动上传
- Excel 页：直接上传查看预览与洞察

---

## 二、推荐演示组合

### 组合 A：工作流 — 智能邮件处理

1. 导入 `03-通用客户咨询.eml`
2. RAG 上传 `02-知识库-通用-default` 文档
3. 邮件页 → 智能处理 → 草稿箱审核

### 组合 B：工作流 — 定价咨询

1. 导入 `04-产品报价FAQ咨询.eml` 或 `01-询价-标准版30席.eml`
2. RAG 上传 `02-知识库-报价-pricing` 文档
3. 工作流模板中心 → 载入「定价/产品咨询回复」→ 运行

### 组合 C：工作流 — 合规审核

1. 导入 `02-UAT上线准入确认.eml`
2. RAG 上传 `02-知识库-制度-policy` 文档
3. 模板中心 → 「对外回复合规审核」（通过不自动外发）

### 组合 D：多 Agent — 询价综合

**方式 1（推荐）**：多 Agent 页 → **准备询价演示**（自动创建邮件+KB+Excel）

**方式 2（手动）**：
1. 导入 `01-询价-标准版30席.eml`，记下 email_id
2. RAG 上传 pricing 文档
3. Excel 上传 `销售库存_202608_询价演示.xlsx`，记下 file_id
4. 多 Agent 页填入 ID → 开始协同 → 草稿箱查看

---

## 三、一键导入系统（可选）

后端已运行时，可在 `backend` 目录执行：

```bash
# 询价全套（邮件+报价库+销售表）
python -m scripts.seed_inquiry_combo_demo --mailbox 你的登录邮箱

# 仅报价知识库
python scripts/seed_pricing_kb.py

# UAT 制度知识库
python -m scripts.seed_uat_email_kb
```

---

## 四、重新生成文件包

```bash
cd demo-data
python generate_demo_files.py
```

会在项目根目录和桌面生成 `demo-data-工作流与多Agent测试包.zip`。

---

*负责人：徐宏卓 · 模块：/workflow · /multi-agent*
