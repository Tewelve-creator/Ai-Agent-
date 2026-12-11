# 工作流 & 多 Agent 协同 — 答辩汇报（完整版）

> 合并自：答辩汇报.pptx + 亮点总结.md

---

## 第一部分：答辩幻灯片概要

共 **19** 页，来源：`工作流与多Agent_答辩汇报.pptx`

### 第 1 页 · 工作流 & 多 Agent 协同

业务亮点 · 技术亮点 · 答辩汇报

负责人：徐宏卓  |  模块：/workflow · /multi-agent

AI Agent 智能办公系统  ·  2026

### 第 2 页 · 目录

CONTENTS

01

模块定位

工作流 vs 多 Agent

02

业务亮点

邮件闭环 · 模板中心 · 询价协同

03

技术亮点

编排分离 · 暂停恢复 · LangGraph

04

架构与接口

跨模块调用 · 核心 API

05

演示与话术

路径 · 追问 · 后续方向

### 第 3 页 · 一、模块定位

固定生产线 vs 临时项目组

工作流 /workflow

多 Agent /multi-agent

• 把「识别→检索→生成→审核→发送」固化成可配置生产线
• 类比：固定 SOP / 流水线
• 适合：流程固定、节点清晰、需人工卡点
• 典型：日常邮件回复审核

• 按任务动态组队，跨邮件 / RAG / Excel 真实协同
• 类比：临时项目组
• 适合：任务复杂、参与方多、需综合决策
• 典型：询价综合（邮件+知识库+销售表）

### 第 4 页 · 共同价值

编排层 + 真实模块 API

不是单点 AI 能力，而是把分散在各模块的能力串成
可演示、可审核、可留痕的办公闭环。

• 业务侧：用户在邮件页完成真实操作（智能处理 / 草稿审核 / 草稿查看）
• 技术侧：编排域通过 Owner Ticket 真实调用邮件、RAG、Excel 等成员 API
• 产品侧：工作流管固定 SOP，多 Agent 管复杂综合任务，互补而非重复

### 第 5 页 · 二、业务亮点 · 工作流

智能邮件处理闭环

收件箱来信 → 邮件识别 → 知识库检索 → AI 起草 → 人工审核 → 发送 / 归档

• 真实业务操作：审核暂停后草稿写入邮件草稿箱；邮件页直接「通过 / 驳回」
• 半自动触发：邮件页「智能处理」确认后再跑，避免误触发
• 人机协同：AI 起草与检索，一线核对价格、承诺与合规后再外发
• 演示路径：智能处理 → 画布日志 → 草稿箱审核 → 发件/归档

### 第 6 页 · 模板中心：三套场景化流程

差异 = 知识库 + 节点链路 + 是否自动外发

智能邮件处理

通用客户来信  |  RAG=default  |  审核通过 → 自动发送

定价/产品咨询

询价 · 席位 · FAQ  |  pricing + RAG优化  |  审核通过 → 自动发送

对外回复合规

制度 · 对外承诺  |  policy + 强制审核  |  通过仅留痕，不自动外发

答辩建议：主线跑通「智能邮件」；另两套用模板讲解差异即可

### 第 7 页 · 二、业务亮点 · 多 Agent

询价综合 = 邮件 + RAG + Excel

理解询价邮件 → 检索报价与交付条款 → 对照销售表核对库存/业绩
输出：可对外回复草稿 + 内部风险提示三条

跨模块真实协同

调用各成员 API，非页面 mock

一键演示数据

准备询价邮件 / 报价库 / 销售表

综合决策输出

对外服务 + 对内风控

结果落邮件草稿箱

[多Agent草稿] 可在邮件页查看

分模块核对依据

Deep link → 邮件 / RAG / Excel

### 第 8 页 · 工作流 vs 多 Agent（业务分工）

互补，不重复

维度

工作流

多 Agent

任务类型

流程固定、节点清晰

任务复杂、参与方多

用户操作

邮件页审核卡点

一键协同 + 草稿箱 + 分模块核对

典型场景

日常邮件回复 SOP

询价综合（邮件+RAG+Excel）

人工介入

审核节点必停

结果汇总 + 草稿落库

### 第 9 页 · 三、技术亮点总览

六大技术点

01

编排与执行分离

HTTP + Owner Ticket 调真实 API

02

有状态流程引擎

waiting_human + resume

03

RAG kb_scope

default / pricing / policy 解析

04

LangGraph 编排

规则 + LLM 双模式规划

05

草稿持久化

工作流待审 / 多 Agent 草稿落库

06

可视化运维

画布 · 拓扑 · 时间线 · 历史

### 第 10 页 · 技术亮点 1：编排与执行分离

编排域不内嵌业务副本

编排域（徐宏卓）

• 工作流画布 /workflow
• 多 Agent /multi-agent
• workflow_runner / graph.py

执行域（各成员）

• 邮件 Agent /email
• RAG /rag
• Excel /excel

→ HTTP →

通过 email_client / rag_client / excel_ppt_client 真实调 REST；
统一 Task 契约：task_id · status · output · artifacts

### 第 11 页 · 技术亮点 2：人机协同暂停 / 恢复

工作流核心状态机

1

执行到 human_review

2

status=waiting_human

3

草稿写入邮件草稿箱

4

邮件页通过/驳回

5

resume 继续流程

• create_review_draft → category=workflow_pending_review
• POST /workflow/{id}/resume（decision / draft / comment）
• 邮件页 WorkflowReviewBar 解析 task_id、workflow_id 完成闭环

### 第 12 页 · 技术亮点 3：多 Agent · LangGraph

规划 → 执行 → 综合 → 落草稿

• StateGraph：planner → executor（graph.py）
• Agent 选择：规则匹配关键词 + 可选 LLM JSON 规划
• 真实调用：_call_email / _call_rag / _call_excel / _call_ppt
• 询价综合：_synthesize_inquiry_response → 对外草稿 + 三条风险
• 演示种子：POST /agents/demo/inquiry-setup
• 协同结束：create_multi_agent_review_draft → [多Agent草稿]
• 运行落库：TaskRecord + agent_runs，支持执行历史

### 第 13 页 · 四、架构关系

编排 → 执行 → 草稿 → 审核恢复

工作流画布

多 Agent 面板

workflow_runner / LangGraph

邮件 API

RAG API

Excel API

草稿箱 审核/查看

工作流：human_review 暂停 → 草稿箱 → WorkflowReviewBar → resume
多 Agent：协同完成 → 草稿箱 [多Agent草稿] → 邮件页查看

### 第 14 页 · 核心 API

答辩可随口报出

POST /workflow/trigger-from-email

邮件确认后触发工作流

POST /workflow/{id}/run

运行工作流

POST /workflow/{id}/resume

人工审核后继续

POST /agents/run

多 Agent 协同执行

POST /agents/demo/inquiry-setup

一键准备询价演示数据

GET  /agents/runs

多 Agent 执行历史

### 第 15 页 · 五、演示路径

答辩现场建议

工作流主线

多 Agent 主线（询价）

• 选中客户邮件 → 智能处理
• 确认触发工作流
• 草稿箱打开待审核草稿
• 修改正文 → 通过 / 驳回
• 通过后发件；驳回归档

• 准备询价演示
• 开始协同
• 看拓扑 / 时间线 / 日志
• 最终输出 → 去草稿箱
• 可选：跳转 RAG / Excel 核对

### 第 16 页 · 答辩话术（约 70 秒）

业务开场 + 技术收束

开场 · 业务（40 秒）

我负责工作流和多 Agent 协同。目标是把邮件、知识库、表格等 AI 能力串成可演示、可审核、可留痕的办公流程。工作流适合固定 SOP；多 Agent 适合复杂综合任务，例如询价要同时理解邮件、查报价、核销售表，并输出对外草稿和内部风险提示。

收束 · 技术（30 秒）

技术上采用编排与执行分离：Owner Ticket 真实调用各成员 API。工作流支持人工审核暂停与 resume；多 Agent 基于 LangGraph 动态组队，询价可综合 synthesis 并自动写入邮件草稿箱。模板中心三套流程差异不仅在 RAG，还在节点链路与是否自动外发。

### 第 17 页 · 评委追问预备

Q & A

Q：工作流和多 Agent 是否重复？

A：不重复：生产线+审核卡点 vs 复杂任务动态组队

Q：多 Agent 能像工作流分步操作吗？

A：当前一键编排；分阶段待办是后续方向

Q：三套模板区别只在 RAG？

A：不只：定价多 RAG 优化；合规不自动发送

Q：技术难点是什么？

A：跨模块鉴权、暂停/resume、多源 synthesis、草稿对接

### 第 18 页 · 已知边界与后续方向

诚实 + 有规划

多 Agent 分阶段待办

现状：一键编排  →  后续：阶段暂停 + 任务中心

工作流 Excel 节点

现状：画布暂无  →  后续：询价专用工作流模板

多 Agent 草稿审核

现状：仅落草稿箱  →  后续：与 resume 审核统一

合规模板策略

现状：通过不自动发  →  已在模板体现，可持续强化

### 第 19 页 · 谢谢

工作流 & 多 Agent 协同  ·  徐宏卓

欢迎提问

---

## 第二部分：详细说明文档

> **负责人**：徐宏卓  
> **模块路由**：`/workflow`（工作流画布）、`/multi-agent`（多 Agent 协同）  
> **API 前缀**：`/api/v1/workflow`、`/api/v1/agents`  
> **文档用途**：答辩汇报、演示脚本、模块交接

---

## 一、模块定位（30 秒版）

| 模块 | 一句话定位 | 类比 |
|------|-----------|------|
| **工作流** | 把「识别 → 检索 → 生成 → 审核 → 发送」固化成可配置的生产线 | 固定 SOP / 流水线 |
| **多 Agent** | 按任务动态组队，跨邮件、RAG、Excel 等模块真实协同 | 临时项目组 |

**共同价值**：不是单点 AI 能力，而是 **编排层 + 各成员真实模块 API**，形成可演示、可审核、可留痕的办公闭环。

---

## 二、业务亮点

### 2.1 工作流（`/workflow`）

#### 核心场景：智能邮件处理闭环

```
收件箱来信 → 邮件识别 → 知识库检索 → AI 起草回复 → 人工审核 → 通过发送 / 驳回归档
```

- **真实业务操作**：审核暂停后，回复草稿自动写入 **邮件草稿箱**；用户在 **邮件页** 直接「通过 / 驳回」，无需回到工作流页点按钮。
- **半自动触发**：邮件页「智能处理」确认后，调用 `POST /api/v1/workflow/trigger-from-email`，用户同意再跑，避免误触发。
- **人机协同**：AI 负责起草与检索，一线负责核对价格、承诺与合规后再外发。

#### 模板中心：三套场景化流程（非仅换知识库）

| 模板 | 业务场景 | 链路差异 | 通过后行为 |
|------|---------|---------|-----------|
| **智能邮件处理流程** | 通用客户来信 | 触发→识别→RAG(default)→AI→审核 | **自动发送** |
| **定价/产品咨询回复** | 询价、席位、FAQ | 多 **RAG 优化** 节点；`kb_scope=pricing` | **自动发送** |
| **对外回复合规审核** | 制度、对外承诺 | `kb_scope=policy`；**强制人工审核** | **仅留痕归档，不自动外发** |

**业务话术**：同一编排引擎，通过换知识库范围、增减节点、调整发送策略，适配 **通用客服 / 销售询价 / 合规对外** 三类邮件场景。

#### 可演示路径（工作流）

1. 邮件页导入或选中客户邮件 → 「智能处理」→ 确认触发  
2. 工作流页查看画布执行日志 / 节点高亮  
3. 邮件页 **草稿箱** 打开 `[工作流待审核]` 草稿 → 修改正文 → 通过 / 驳回  
4. 通过后流程继续（发件箱 / 归档），驳回走归档分支  

---

### 2.2 多 Agent 协同（`/multi-agent`）

#### 核心场景：复杂综合任务（询价 = 邮件 + RAG + Excel）

典型任务描述：

> 理解客户询价邮件诉求，检索产品报价与交付条款知识，再对照销售表格核对库存/区域业绩是否支持承诺，最后输出：**可对外回复草稿 + 内部风险提示三条**。

#### 业务价值

| 能力 | 说明 |
|------|------|
| **跨模块真实协同** | 邮件理解、知识库检索、Excel 洞察分别调用各成员 API，非单页 mock |
| **一键演示数据** | 「准备询价演示」自动创建询价邮件、报价知识库、销售 Excel |
| **综合决策输出** | 对外可发草稿 + 内部三条风险提示，兼顾 **对外服务** 与 **对内风控** |
| **协同结果落邮件** | 协同完成后自动写入 **邮件草稿箱**（`[多Agent草稿]`），可在邮件模块查看完整正文 |
| **分模块核对依据** | 最终输出提供 deep link：邮件收件箱 / RAG 检索 / Excel 文件 |

#### 可演示路径（多 Agent）

1. 多 Agent 页 → **准备询价演示**（自动填充 `email_id`、`file_id`、任务描述）  
2. **开始协同** → 查看协同拓扑、时间线、执行日志  
3. **最终输出** → 「可对外回复草稿」「内部风险提示」→ **去草稿箱查看**  
4. 可选：展开全部拓扑 Modal；跳转 RAG / Excel 页核对检索与表格依据  

#### 与工作流的业务分工（答辩常用）

| 维度 | 工作流 | 多 Agent |
|------|--------|----------|
| 任务类型 | 流程固定、节点清晰 | 任务复杂、参与方多 |
| 用户操作 | 邮件页审核卡点 | 一键协同 + 草稿箱查看 + 分模块核对 |
| 典型场景 | 日常邮件回复 SOP | 询价综合（邮件+RAG+Excel） |
| 人工介入 | 审核节点必停 | 当前以结果汇总 + 草稿落库为主 |

---

## 三、技术亮点

### 3.1 编排与执行分离

```
┌─────────────────┐     Owner Ticket      ┌──────────────────┐
│ 工作流 / 多Agent │ ──HTTP 调用────────► │ 邮件 / RAG / Excel │
│   （编排域）     │                       │   （执行域）       │
└─────────────────┘                       └──────────────────┘
```

- 编排层不内嵌业务逻辑副本，通过 `email_client`、`rag_client`、`excel_ppt_client` 等 **真实调各模块 REST API**。
- 跨成员调用遵循统一 Task 契约（`task_id`、`status`、`output`、`artifacts`），见 `docs/TEAM_MODULES.md`。

**关键文件**：

- `backend/app/agents/orchestrator/email_client.py`
- `backend/app/agents/orchestrator/rag_client.py`
- `backend/app/agents/orchestrator/excel_ppt_client.py`

---

### 3.2 工作流：有状态流程引擎 + 人机协同暂停/恢复

| 能力 | 实现要点 |
|------|---------|
| 画布 DSL | 节点类型：`trigger`、`email_recognize`、`rag_search`、`rag_optimize`、`ai_generate`、`human_review`、`auto_send`、`archive` |
| 执行引擎 | `workflow_runner.py` 按 DAG 逐步执行，上下文在节点间传递 |
| 人工审核暂停 | 到达 `human_review` 且无决策时 `status=waiting_human`，流程挂起 |
| 草稿持久化 | `create_review_draft()` 写入邮件草稿箱，`category=workflow_pending_review` |
| 审核恢复 | `POST /api/v1/workflow/{id}/resume`，携带 `decision`、`draft`、`comment` |
| 邮件页闭环 | 解析草稿 `task_id` / `workflow_id`，邮件详情内嵌 `WorkflowReviewBar` 通过/驳回 |

**关键文件**：

- `backend/app/agents/orchestrator/workflow_runner.py`
- `backend/app/services/workflow_trigger_service.py`
- `frontend/src/pages/Workflow/`
- `frontend/src/pages/Email/components/WorkflowReviewBar.tsx`

---

### 3.3 工作流：RAG 范围解析（kb_scope）

画布节点配置 `kb_scope`，编排层自动匹配知识库：

| kb_scope | 匹配关键词（name/category） |
|----------|---------------------------|
| `default` | 默认、通用、未分类 |
| `pricing` | 产品、报价、价目、席位 |
| `policy` | 制度、规范、政策、规章 |

实现：`rag_client.resolve_knowledge_base_id()` → 调用 `/api/v1/rag/search`。

---

### 3.4 多 Agent：LangGraph 编排 + 规则/LLM 双模式规划

| 能力 | 实现要点 |
|------|---------|
| 状态图 | `StateGraph`：`planner` → `executor`（`graph.py`） |
| Agent 选择 | 规则匹配任务关键词 + 可选 LLM JSON 规划 |
| 真实调用 | `_call_email`、`_call_rag`、`_call_excel`、`_call_ppt` 等 |
| 询价综合 | `_is_inquiry_combo_task()` + `_synthesize_inquiry_response()` |
| 演示种子 | `inquiry_demo_service.seed_inquiry_demo()` + `POST /agents/demo/inquiry-setup` |
| 运行落库 | `TaskRecord` + `agent_runs` 双写，支持执行历史查询 |

**关键文件**：

- `backend/app/agents/orchestrator/graph.py`
- `backend/app/services/inquiry_demo_service.py`
- `backend/app/api/v1/endpoints/agents.py`
- `frontend/src/pages/MultiAgent/`

---

### 3.5 多 Agent：协同完成后草稿持久化

协同结束若存在可对外草稿（询价 synthesis 或邮件 reply），自动：

1. 调用 `create_multi_agent_review_draft()` 写入草稿箱  
2. 主题前缀 `[多Agent草稿]`，分类 `multi_agent_draft`  
3. 响应返回 `draft_email_id`，前端提示并跳转 `/email?folder=drafts&id=...`  
4. 最终输出项 `view_path` 指向草稿箱  

**关键文件**：

- `backend/app/agents/orchestrator/email_client.py` → `create_multi_agent_review_draft`
- `backend/app/agents/orchestrator/graph.py` → `_persist_collaboration_draft`

---

### 3.6 前端：可视化与可运维

| 能力 | 说明 |
|------|------|
| 工作流画布 | React Flow，拖拽节点、连线、导入/导出 JSON、发布运行 |
| 模板中心 | 三套预置模板一键载入画布 |
| 多 Agent 拓扑 | 协同 Agent 节点与依赖关系可视化，「展开全部」大图 Modal |
| 协同时间线 | 各 Agent 执行阶段时间序 |
| 执行历史 | 多 Agent 历史任务列表与日志详情 |

---

## 四、架构关系图

```mermaid
flowchart TB
  subgraph orchestration [编排域 - 徐宏卓]
    WF[工作流画布 /workflow]
    MA[多 Agent /multi-agent]
    WR[workflow_runner]
    GR[graph.py LangGraph]
  end

  subgraph execution [执行域 - 各成员模块]
    EM[邮件 Agent /email]
    RG[RAG /rag]
    EX[Excel /excel]
  end

  WF --> WR
  MA --> GR
  WR -->|HTTP + Owner Ticket| EM
  WR -->|HTTP + Owner Ticket| RG
  GR -->|HTTP + Owner Ticket| EM
  GR -->|HTTP + Owner Ticket| RG
  GR -->|HTTP + Owner Ticket| EX

  WR -->|human_review 暂停| DRAFT1[邮件草稿箱 workflow_pending_review]
  GR -->|协同完成| DRAFT2[邮件草稿箱 multi_agent_draft]

  DRAFT1 -->|WorkflowReviewBar 通过/驳回| RESUME[workflow resume]
  RESUME --> WR
```

---

## 五、核心 API 一览

| 接口 | 用途 |
|------|------|
| `POST /api/v1/workflow/trigger-from-email` | 邮件确认后触发工作流 |
| `POST /api/v1/workflow/{id}/run` | 运行工作流 |
| `POST /api/v1/workflow/{id}/resume` | 人工审核后继续 |
| `POST /api/v1/agents/run` | 多 Agent 协同执行 |
| `POST /api/v1/agents/demo/inquiry-setup` | 一键准备询价演示数据 |
| `GET /api/v1/agents/runs` | 多 Agent 执行历史 |

---

## 六、答辩话术模板

### 6.1 开场（业务，约 40 秒）

> 我负责 **工作流** 和 **多 Agent 协同**。目标是把分散在各模块的 AI 能力——邮件、知识库、表格——串成 **可演示、可审核、可留痕** 的办公流程。  
> 工作流适合 **固定 SOP**，例如客户来信自动检索、AI 起草、人工审核后发送；多 Agent 适合 **复杂综合任务**，例如询价要同时理解邮件、查报价条款、核对销售表，并输出对外草稿和内部风险提示。

### 6.2 技术收束（约 30 秒）

> 技术上采用 **编排与执行分离**：编排层通过 Owner Ticket 真实调用各成员 API，不是页面 mock。工作流支持 **人工审核暂停与 resume**；多 Agent 基于 LangGraph 动态组队，询价场景可 **综合 synthesis** 并 **自动写入邮件草稿箱**。模板中心三套流程差异不仅在 RAG 知识库，还在节点链路与是否自动外发。

### 6.3 评委追问预备

| 问题 | 建议回答 |
|------|---------|
| 工作流和多 Agent 是否重复？ | 不重复：工作流=固定生产线+审核卡点；多 Agent=复杂任务动态组队。 |
| 多 Agent 能像工作流那样分步操作吗？ | 当前是编排驱动一键跑完；复杂任务结果落草稿箱与各模块 deep link；分阶段待办是后续方向。 |
| 三套模板区别只在 RAG？ | 不只在 RAG：定价版多 RAG 优化；合规版审核通过不自动发送。 |
| 技术难点是什么？ | 跨模块鉴权调用、工作流 waiting_human/resume 状态机、询价多源 synthesis、草稿与邮件模块对接。 |

---

## 七、演示检查清单

### 工作流

- [ ] 登录邮箱与收件箱邮件一致  
- [ ] 邮件页「智能处理」可触发，草稿箱出现 `[工作流待审核]`  
- [ ] 邮件页通过/驳回后流程继续  
- [ ] 模板中心三套模板可载入画布  

### 多 Agent（询价）

- [ ] 「准备询价演示」成功，自动填充 ID  
- [ ] 协同完成后执行日志含「可对外回复草稿」「风险提示」  
- [ ] 草稿箱出现 `[多Agent草稿]`  
- [ ] RAG / Excel deep link 可打开对应数据  

---

## 八、已知边界与后续方向

| 项 | 现状 | 后续 |
|----|------|------|
| 多 Agent 分阶段跨页待办 | 未做，一键编排 | 阶段暂停 + 任务中心 |
| 工作流 Excel 节点 | 画布暂无 | 询价专用工作流模板 |
| 多 Agent 草稿审核 | 仅落草稿箱，无 WorkflowReviewBar | 可与工作流 resume 统一 |
| 合规模板 | 通过后不自动发送 | 已在模板设计体现 |

---

## 九、关键代码索引

```
backend/app/agents/orchestrator/
├── workflow_runner.py      # 工作流节点执行、暂停、resume
├── graph.py                # 多 Agent LangGraph、询价 synthesis、草稿持久化
├── email_client.py         # 编排域 → 邮件 API
├── rag_client.py           # kb_scope 解析与 RAG 检索
└── excel_ppt_client.py     # Excel / PPT 调用

backend/app/services/
├── workflow_trigger_service.py   # 邮件触发、默认智能邮件流程
└── inquiry_demo_service.py       # 询价演示数据种子

frontend/src/pages/
├── Workflow/               # 画布、模板中心、运行面板
├── MultiAgent/             # 协同面板、拓扑、最终输出
└── Email/                  # 智能处理、WorkflowReviewBar、草稿审核
```

---

*文档版本：2026-08-26 · 与当前 dev 分支实现一致*

---

*完整版由 merge_docs.py 自动生成*
