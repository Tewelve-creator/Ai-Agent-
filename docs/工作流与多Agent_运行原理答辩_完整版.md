# 工作流 & 多 Agent — 运行原理答辩（完整版）

> 合并自：运行原理答辩.pptx + 运行原理指南.md

---

## 第一部分：答辩幻灯片概要

共 **16** 页，来源：`工作流与多Agent_运行原理答辩.pptx`

### 第 1 页 · 工作流 & 多 Agent

运行原理深度答辩

业务意义 · LangGraph · 运行原理 · 核心代码

徐宏卓  |  /workflow  /multi-agent

### 第 2 页 · 答辩目录

01

工作流业务意义

02

LangGraph 与流程图原理

03

工作流运行原理

04

Top K / 阈值 / 节点库

05

邮件 ID 触发原理

06

多 Agent 业务意义

07

多 Agent vs 工作流

08

询价复杂流程运行

09

核心运行代码

### 第 3 页 · 一、工作流业务意义

把邮件处理 SOP 产品化

企业邮件不是「AI 写一段话」，而是固定流程：

来信 → 理解 → 查知识库 → AI 起草 → 人工审核 → 发送/归档

可预期

同样类型邮件走同样节点链路

可审核

AI 草稿必须经人确认才能外发

可留痕

每步有日志、草稿、审核结果

类比：固定 SOP / 流水线 — 让 AI 做重复劳动，人做关键决策

### 第 4 页 · 二、LangGraph 是什么

有状态图编排框架

• Node 节点：一个函数，读状态→做事→写回状态
• Edge 边：节点间执行顺序
• State 状态：logs / context / branch / status
• 画布方块 = LangGraph 节点
• 画布连线 = LangGraph 边

工作流中的体现

trigger 节点

graph.add_node + _run_step

连线

graph.add_edge(source,target)

通过/驳回

add_conditional_edges + branch

暂停

status=waiting_human → END

恢复

resume 注入 decision 再跑

### 第 5 页 · LangGraph 在两个模块中的区别

工作流 LangGraph

多 Agent LangGraph

• 图来自用户画布 JSON
• 节点 10 种（trigger/rag/审核…）
• 边由用户拖拽，可有条件分支
• build_and_run_workflow() 编译

• 图固定：planner → executor
• Agent 组合由 planner 动态决定
• build_orchestrator() 编译
• 复杂在 executor 内多 API 调用

### 第 6 页 · 三、工作流运行原理

端到端

1

① 读取 nodes+edges

2

② 每节点注册 handler

3

③ _run_step 按 nodeType 分发

4

④ context 在节点间传递

5

⑤ human_review 暂停

6

⑥ resume 恢复执行

• WorkflowRunState：logs（累加）+ context（合并）+ branch + status
• 节点类型：trigger → email_recognize → rag_search → ai_generate → human_review → auto_send/archive
• RAG 失败默认不阻断（strict=false），邮件流程仍可继续

### 第 7 页 · Top K · 相似度阈值 · 节点库

Top K（召回数量）

• 最多取 K 条相关片段
• config.top_k 默认 5
• 询价模板常用 8
• K 大=材料多但噪声增

score_threshold

• 只保留 score≥阈值
• 默认 0.6（0~1）
• 先取 top_k×3 再过滤
• 无命中流程仍可继续

节点库（10 种）

• 基础：触发/分支/延时
• AI：识别/RAG/优化/生成
• 动作：审核/发送/归档
• UI 清单→_run_step 分发

### 第 8 页 · 五、邮件 ID 触发流程原理

邮件页选中
email_id=72

用户确认
智能处理

POST trigger-
from-email

注入 context
.email_id=72

各节点从
context 读取

trigger 不再
自动取收件箱

RAG 用邮件
主题做 question

审核草稿
写入草稿箱

关键：运行前注入 initial_context.email_id，后续节点 _resolve_email_id() 统一读取

### 第 9 页 · 六、多 Agent 业务意义

复杂任务临时组队

有些任务无法预先画成固定流程，例如：
理解询价邮件 + 查报价 + 核销售表 + 对外草稿 + 内部风险提示

跨模块

邮件+RAG+Excel 一次协同

综合决策

对外草稿 + 内部风险

真实调用

各 Agent 调真实 API

结果落库

草稿箱 + deep link 核对

### 第 10 页 · 七、多 Agent vs 工作流

维度

工作流

多 Agent

定位

固定 SOP / 流水线

临时项目组

流程谁定

用户画布拖拽

planner 动态选 Agent

LangGraph

画布 JSON 多节点

固定 planner→executor

人工卡点

human_review 必停

结果汇总+草稿落库

典型场景

日常邮件回复

询价综合

### 第 11 页 · 八、询价复杂流程（真实场景）

准备询价演示
(邮件+KB+Excel)

→

POST /agents/run
(task+email_id+file_id)

→

planner 选
email/rag/excel

→

executor
真实调 API

→

synthesis
草稿+风险3条

→

写入草稿箱
[多Agent草稿]

• 邮件 Agent：POST /email/{id}/extract + /reply — 理解客户 30 席询价诉求
• RAG Agent：POST /rag/search scope=pricing — 检索报价与交付条款
• Excel Agent：POST /excel/agent insight — 核对华东库存/业绩是否支撑承诺

### 第 12 页 · 核心代码 ① 工作流 LangGraph 编译

workflow_runner.py

graph = StateGraph(WorkflowRunState)
for nid, node in node_map.items():
    graph.add_node(nid, lambda s: _run_step(node, s))
graph.add_edge(START, entry)  # entry = 画布起点
graph.add_conditional_edges(nid, router, path_map)  # 通过/驳回
final = graph.compile().invoke({"logs":[], "context":{email_id:72}, ...})

# RAG 节点：Top K + 阈值
result = rag_client.search(question, top_k=5, score_threshold=0.6, ...)
ctx["rag_items"] = result["items"]

# 人工审核暂停
if no decision: return {"status": "waiting_human", "context": ctx}

### 第 13 页 · 核心代码 ② 多 Agent 编排

graph.py

def build_orchestrator():
    graph = StateGraph(OrchestratorState)
    graph.add_node("planner", planner)    # 选 Agent
    graph.add_node("executor", executor)  # 逐个调用
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor"); graph.add_edge("executor", END)
    return graph.compile()

def executor(state):
    for agent in selected:
        if agent_id=="email_agent": email_out = _call_email(...)
        elif agent_id=="rag_agent":   rag_out   = _call_rag(...)
        elif agent_id=="excel_agent": excel_out = _call_excel(...)
    if _is_inquiry_combo_task(task):
        inquiry_pack = _synthesize_inquiry_response(...)
    draft_id = _persist_collaboration_draft(...)  # 写入草稿箱

### 第 14 页 · 核心代码 ③ 邮件 ID 触发

workflow.py

@router.post("/trigger-from-email")
async def trigger_workflow_from_email(body, owner_id, db):
    email = await get_owned_email(db, email_id=body.email_id, ...)
    workflow = await resolve_trigger_workflow(db, owner_id=owner_id)
    initial_context = {
        "owner_id": owner_id,
        "email_id": body.email_id,      # ← 注入邮件 ID
        "account_email": email.mailbox,
    }
    result = build_and_run_workflow(nodes, edges, initial_context, ...)

### 第 15 页 · 答辩速记

30 秒回答

Q：工作流业务意义？

A：SOP 产品化：可预期、可审核、可留痕

Q：LangGraph？

A：画布→状态图，节点执行+条件分支+暂停恢复

Q：Top K/阈值？

A：K=最多几条；阈值=多相关才进上下文

Q：邮件 ID 怎么跑？

A：trigger-from-email 注入 context，各节点读取

Q：多 Agent 意义？

A：复杂任务组队，跨模块真实调用+综合输出

Q：两者区别？

A：固定流程+审核 vs 动态组队+综合决策

### 第 16 页 · 谢谢

工作流 & 多 Agent 运行原理

---

## 第二部分：详细说明文档

> **负责人**：徐宏卓  
> **对应模块**：`/workflow`、`/multi-agent`  
> **本文档定位**：回答「业务意义、LangGraph 用途、运行原理、RAG 参数、节点库、邮件 ID 触发、核心代码」

---

## 一、工作流的业务意义

### 1.1 解决什么问题

企业邮件处理不是「AI 写一段话」就结束，而是固定 SOP：

```
客户来信 → 理解诉求 → 查制度/报价 → AI 起草 → 人工审核 → 发送或归档
```

**工作流的价值**：把这条 SOP **固化成可配置、可重复、可留痕的生产线**，而不是每次靠人工记忆步骤。

### 1.2 三个业务关键词

| 关键词 | 含义 | 系统体现 |
|--------|------|---------|
| **可预期** | 同样类型邮件走同样节点链路 | 画布 DSL + 模板中心 |
| **可审核** | AI 草稿必须经人确认才能外发 | `human_review` 暂停 + 邮件页通过/驳回 |
| **可留痕** | 每步有日志、草稿、审核结果 | 执行日志 + 草稿箱 + resume 记录 |

### 1.3 真实业务场景

- **通用客服**：来信 → RAG(default) → AI 草稿 → 审核 → 发送  
- **销售询价**：来信 → RAG(pricing) → RAG 优化 → AI 草稿 → 商务审核 → 发送  
- **合规对外**：来信 → RAG(policy) → AI 草稿 → **强制审核** → **仅留痕，不自动外发**

**一句话**：工作流 = **把办公 SOP 产品化**，让 AI 负责重复劳动，人负责关键决策。

---

## 二、LangGraph 是什么？流程图原理及在工作流中的体现

### 2.1 LangGraph 是什么

LangGraph 是 **有状态图（StateGraph）编排框架**：

- **节点（Node）**：一个函数，读状态、做一件事、写回状态  
- **边（Edge）**：节点之间的执行顺序  
- **状态（State）**：在节点间传递的上下文（日志、邮件 ID、RAG 结果、草稿等）

可以理解为：**画布上的每个方块 = LangGraph 的一个节点；连线 = 边**。

### 2.2 流程图原理 → 代码映射

| 画布概念 | LangGraph 概念 | 工作流实现 |
|---------|---------------|-----------|
| 节点库拖拽一个「RAG 检索」 | `graph.add_node("n3", handler)` | 每个画布节点注册一个 handler |
| 节点之间连线 | `graph.add_edge("n2", "n3")` | edges 数组定义 source/target |
| 人工审核「通过/驳回」分叉 | `add_conditional_edges` + `branch` | 根据 `branch` 选「通过→发送」或「驳回→归档」 |
| 流程结束 | `graph.add_edge(last, END)` | 无出边节点连 END |
| 运行上下文 | `WorkflowRunState` | `logs` + `context` + `branch` + `status` |

### 2.3 工作流中的 LangGraph 编译过程

后端 `build_and_run_workflow()` 做的事：

1. 读取画布 JSON 的 `nodes` + `edges`  
2. 为每个 node 创建 handler → 实际调用 `_run_step(node, state)`  
3. 按 edges 连边；`human_review` 等多出边节点用 **条件路由**  
4. `graph.compile().invoke(initial_state)` 一次性跑完（或暂停在 `waiting_human`）

**核心状态定义**：

```python
class WorkflowRunState(TypedDict):
    logs: Annotated[list[dict], operator.add]      # 各节点日志累加
    context: Annotated[dict, _merge_dict]          # 上下文合并（email_id、rag_items、draft…）
    branch: str                                     # 条件分支选择（通过/驳回）
    status: str                                     # running / waiting_human / success / failed
```

### 2.4 多 Agent 中的 LangGraph（对比）

多 Agent 也用 LangGraph，但图更简单：

```
START → planner（选 Agent）→ executor（逐个调用）→ END
```

- **工作流 LangGraph**：图来自 **用户画布**，节点类型固定 10 种，边由用户拖拽  
- **多 Agent LangGraph**：图 **固定两节点**，Agent 组合由 planner 动态决定

---

## 三、工作流运行原理（端到端）

### 3.1 两种触发方式

| 方式 | 入口 | email_id 来源 |
|------|------|--------------|
| **画布手动运行** | 工作流页点「运行」，可填 email_id | 运行参数 / context |
| **邮件页智能处理** | `POST /workflow/trigger-from-email` | 当前选中邮件自动注入 |

### 3.2 单节点执行逻辑（`_run_step`）

每个节点类型有独立分支：

| nodeType | 做什么 | 写入 context |
|----------|--------|-------------|
| `trigger` | 启动，可选自动取收件箱第一封 | `email_id`, `email` |
| `email_recognize` | 调 `/email/{id}/extract` | `extract` |
| `rag_search` | 调 `/rag/search` | `rag_items`, `rag_hits` |
| `rag_optimize` | 按 score 重排，截断 keep 条 | 更新 `rag_items` |
| `ai_generate` | LLM/启发式生成回复草稿 | `draft` |
| `human_review` | 无决策 → 暂停；有决策 → 继续 | `pending_review` |
| `auto_send` | 写发件箱 | `sent_email_id` |
| `archive` | 归档 | `archived` |

### 3.3 人工审核暂停机制

```
到达 human_review 且无 __review_decision
    → status = waiting_human
    → create_review_draft() 写入邮件草稿箱
    → LangGraph 路由到 END（流程挂起）

用户邮件页点击通过/驳回
    → POST /workflow/{id}/resume
    → 注入 __review_decision / __review_draft
    → 从 human_review 节点恢复，branch=通过/驳回
    → 继续 auto_send 或 archive
```

---

## 四、RAG 参数：Top K、相似度阈值、节点库

### 4.1 Top K（召回数量）

- **含义**：从知识库最多取 **K 条** 与问题最相关的文档片段  
- **配置位置**：RAG 检索节点 `config.top_k`（默认 5）  
- **代码**：`rag_client.search(top_k=top_k)` → 调 `POST /rag/search`  
- **业务理解**：K 越大，参考材料越多，但噪声也可能增加；询价模板常用 `top_k=8`

### 4.2 相似度阈值（score_threshold）

- **含义**：只保留 **score ≥ 阈值** 的片段，低于阈值的视为「不够相关」丢弃  
- **配置位置**：RAG 检索节点 `config.score_threshold`（默认 0.6，范围 0~1）  
- **代码逻辑**（`rag_client.search`）：
  1. 先向 RAG 多取 `top_k * 3` 条（避免过滤后过少）  
  2. 逐条判断 `score >= score_threshold`  
  3. 保留不超过 `top_k` 条写入 `context.rag_items`  
- **业务理解**：
  - 阈值 **高（0.7~0.8）**：更严格，适合合规/制度类  
  - 阈值 **低（0.5）**：更宽松，适合报价 FAQ 类  
  - **无命中时流程仍可继续**（除非节点设 `strict=true`）

### 4.3 节点库（Node Library）

前端 `constants.ts` 定义 **10 种可拖拽节点**：

| 分组 | 节点类型 | 作用 |
|------|---------|------|
| 基础 | trigger / condition / delay | 启动、分支、等待 |
| AI | email_recognize / rag_search / rag_optimize / ai_generate | 理解、检索、精炼、生成 |
| 动作 | human_review / auto_send / archive | 审核、发送、归档 |

**节点库 ≠ 运行时引擎**：节点库是 **UI 侧组件清单**；运行时由 `workflow_runner._run_step` 按 `nodeType` 分发执行。

### 4.4 kb_scope（知识库范围）

| kb_scope | 匹配知识库 | 模板 |
|----------|-----------|------|
| `default` | 默认/通用 | 智能邮件处理 |
| `pricing` | 产品/报价/价目 | 定价/产品咨询 |
| `policy` | 制度/规范/政策 | 对外回复合规 |

实现：`rag_client.resolve_knowledge_base_id(kb_scope)` 按 name/category 关键词匹配。

---

## 五、通过邮件 ID 执行流程画布的原理

### 5.1 完整链路

```
邮件页选中 id=72 的询价邮件
    ↓ 用户点「智能处理」并确认
POST /api/v1/workflow/trigger-from-email  { email_id: 72 }
    ↓
① 校验邮件归属（owner_id）
② resolve_trigger_workflow() 选工作流（或自动创建「智能邮件处理」）
③ 构造 initial_context = { owner_id, email_id: 72, account_email, trigger: "user_confirm" }
④ build_and_run_workflow(nodes, edges, initial_context)
    ↓
trigger 节点：从 context 读到 email_id=72，不再自动取收件箱
email_recognize：调 GET/POST /email/72/extract
rag_search：用邮件主题/正文拼 question 去检索
ai_generate：结合 rag_items 生成 draft
human_review：暂停，草稿写入草稿箱
    ↓
返回 status=waiting_human，前端跳转草稿箱审核
```

### 5.2 email_id 在上下文中的传递

```python
def _resolve_email_id(state, config) -> int | None:
    # 优先级：context.email_id → config.email_id → context.email.id
```

**关键**：`trigger-from-email` 在 **运行前** 就把 `email_id` 写入 `initial_context`，后续所有邮件/RAG/AI 节点都从 context 取，无需用户在工作流页再填。

### 5.3 与工作流页手动运行的区别

| | 邮件页触发 | 工作流页手动运行 |
|--|-----------|----------------|
| email_id | 自动注入 | 需手填或 trigger 节点自动取收件箱第一封 |
| 工作流选择 | 自动选邮件类工作流 | 选当前画布 |
| 用户体验 | 真实业务操作 | 开发/调试 |

---

## 六、多 Agent 协同的业务意义

### 6.1 解决什么问题

有些任务 **无法预先画成固定流程**，例如：

> 理解询价邮件 + 查报价知识库 + 核对销售表 + 输出对外草稿 + 内部风险提示

参与模块多、依赖关系随任务变化，需要 **临时组队**。

### 6.2 三个业务关键词

| 关键词 | 含义 |
|--------|------|
| **跨模块** | 一次任务同时用邮件、RAG、Excel |
| **综合决策** | 不只出草稿，还出内部风险提示 |
| **真实调用** | 各 Agent 调真实 API，结果可回各功能页核对 |

### 6.3 典型真实场景：客户询价

1. 客户邮件问：30 席标准版报价、交付周期、华东资源  
2. **邮件 Agent**：理解诉求、提取关键问题  
3. **RAG Agent**：检索报价单、交付条款  
4. **Excel Agent**：核对销售表库存/区域业绩是否支撑承诺  
5. **编排器 synthesis**：生成「可对外回复草稿 + 内部风险提示三条」  
6. **落草稿箱**：业务人员在邮件模块查看、修改、发送  

---

## 七、多 Agent 协同 vs 工作流

| 维度 | 工作流 | 多 Agent |
|------|--------|----------|
| **定位** | 固定 SOP / 流水线 | 临时项目组 |
| **流程谁定** | 用户在画布拖拽节点连线 | planner 按任务关键词/LLM 选 Agent |
| **LangGraph 图** | 来自画布 JSON，节点多、可有条件分支 | 固定 planner→executor 两节点 |
| **人工卡点** | human_review 必停，邮件页审核 | 当前以结果汇总 + 草稿落库为主 |
| **典型场景** | 日常邮件回复 | 询价综合（邮件+RAG+Excel） |
| **模板** | 模板中心三套 | 「准备询价演示」一键种子数据 |
| **是否重复** | **不重复**：工作流管「固定流程+审核」，多 Agent 管「复杂动态协同」 |

---

## 八、多 Agent 复杂流程运行原理（询价真实场景）

### 8.1 时序

```
POST /agents/run { task, email_id, file_id }
    ↓
LangGraph: planner
    关键词命中「询价/报价/表格/核对」→ 选 email_agent + rag_agent + excel_agent
    ↓
LangGraph: executor（按 selected 顺序）
    ├─ _call_email(email_id)     → POST /email/{id}/extract + /reply
    ├─ _call_rag(task)           → POST /rag/search (scope=pricing)
    └─ _call_excel(file_id)       → POST /excel/agent action=insight
    ↓
_is_inquiry_combo_task(task) == True
    → _synthesize_inquiry_response(email_out, rag_out, excel_out)
    → external_draft + internal_risks[3]
    ↓
_persist_collaboration_draft()
    → create_multi_agent_review_draft() 写入邮件草稿箱
    ↓
返回 output.summary + inquiry_synthesis + draft_email_id
```

### 8.2 planner 两种模式

| 模式 | 条件 | 行为 |
|------|------|------|
| **LLM 规划** | 配置了 LLM | `chat_json` 返回 agents 列表 |
| **规则兜底** | LLM 不可用或失败 | `_pick_agents(task)` 关键词匹配 |

### 8.3 synthesis 做什么

把三个 Agent 的返回 **合成一份业务结论**：

- **对外草稿**：基于邮件 reply + RAG 报价条款  
- **内部风险**：Excel 是否真实核对、RAG 是否命中、客户诉求是否需升级审批  

---

## 九、两个模块核心运行代码

### 9.1 工作流：LangGraph 编译 + 单节点执行

**文件**：`backend/app/agents/orchestrator/workflow_runner.py`

#### （1）编译画布为 LangGraph

```python
graph = StateGraph(WorkflowRunState)

for nid, node in node_map.items():
    graph.add_node(nid, make_handler(node))  # handler 内部调 _run_step(node, state)

graph.add_edge(START, entry)  # entry = 画布起点

# 人工审核等多出边 → 条件路由
graph.add_conditional_edges(nid, make_router(), path_map)

compiled = graph.compile()
final = compiled.invoke(initial)  # initial.context 含 email_id
```

#### （2）RAG 节点执行（Top K + 阈值）

```python
elif ntype == "rag_search":
    top_k = int(config.get("top_k") or 5)
    score_threshold = float(config.get("score_threshold") or 0.6)
    kb_id = rag_client.resolve_knowledge_base_id(kb_scope, owner_id=owner_id)
    result = rag_client.search(
        question=question,
        knowledge_base_id=kb_id,
        top_k=top_k,
        score_threshold=score_threshold,
        owner_id=owner_id,
    )
    ctx["rag_items"] = result.get("items")
    ctx["rag_hits"] = result.get("hit_count")
```

#### （3）人工审核暂停

```python
elif ntype == "human_review":
    if decision not in {"approve", "reject", ...}:
        ctx["pending_review"] = { "draft": draft, "email_id": ..., ... }
        return { "status": "waiting_human", "context": ctx, ... }
```

---

### 9.2 多 Agent：LangGraph 规划 + 执行 + 综合

**文件**：`backend/app/agents/orchestrator/graph.py`

#### （1）构建编排图

```python
def build_orchestrator():
    graph = StateGraph(OrchestratorState)
    graph.add_node("planner", planner)      # 选 Agent
    graph.add_node("executor", executor)    # 逐个调用
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", END)
    return graph.compile()
```

#### （2）planner：选 Agent

```python
def planner(state):
    selected = _pick_agents_llm(task) or _pick_agents(task)  # LLM 优先，规则兜底
    return { "selected_agents": selected, "plan": [...], "planner_source": ... }
```

#### （3）executor：真实调用 + 询价综合

```python
def executor(state):
    for agent in selected:
        if agent_id == "email_agent":
            email_out = _call_email(state, agent, logs)
        elif agent_id == "rag_agent":
            rag_out = _call_rag(state, agent, logs)
        elif agent_id == "excel_agent":
            excel_out = _call_excel(state, agent, logs)

    if _is_inquiry_combo_task(task):
        inquiry_pack = _synthesize_inquiry_response(
            task=task, email_out=email_out, rag_out=rag_out, excel_out=excel_out
        )
    return { "result": summary, "inquiry_synthesis": inquiry_pack, ... }
```

#### （4）运行入口

```python
def run_multi_agent_task(task, *, owner_id, file_id, email_id):
    graph = build_orchestrator()
    final = graph.invoke({
        "task": task, "owner_id": owner_id,
        "file_id": file_id, "email_id": email_id, ...
    })
    draft_email_id = _persist_collaboration_draft(...)
    return { "task_id": task_id, "output": { ... "draft_email_id": draft_email_id } }
```

---

### 9.3 邮件 ID 触发工作流（API 层）

**文件**：`backend/app/api/v1/endpoints/workflow.py`

```python
@router.post("/trigger-from-email")
async def trigger_workflow_from_email(body, owner_id, db):
    email = await get_owned_email(db, email_id=body.email_id, owner_id=owner_id)
    workflow = await resolve_trigger_workflow(db, owner_id=owner_id)

    initial_context = {
        "owner_id": owner_id,
        "email_id": body.email_id,           # ← 关键：注入邮件 ID
        "trigger": "user_confirm",
        "account_email": email.mailbox,
    }

    result = build_and_run_workflow(
        nodes=workflow.nodes, edges=workflow.edges,
        initial_context=initial_context, workflow_id=workflow.id,
    )
    return result
```

---

## 十、答辩速记卡

| 问题 | 30 秒回答 |
|------|----------|
| 工作流业务意义？ | 把邮件处理 SOP 产品化：可预期、可审核、可留痕 |
| LangGraph 干什么？ | 把画布节点编译成状态图，按边驱动执行，支持暂停/分支 |
| Top K / 阈值？ | K=最多取几条；阈值=多相关的才进上下文 |
| 节点库？ | UI 侧 10 种节点类型，运行时 `_run_step` 按类型分发 |
| 邮件 ID 怎么跑流程？ | trigger-from-email 注入 context.email_id，各节点从 context 取 |
| 多 Agent 业务意义？ | 复杂任务临时组队，跨模块真实调用 + 综合输出 |
| 两者区别？ | 固定流程+审核卡点 vs 动态组队+综合决策 |
| 询价怎么跑？ | planner 选 3 Agent → 真实 API → synthesis → 草稿箱 |

---

*文档版本：2026-08-26 · 基于 dev 分支源码*

---

*完整版由 merge_docs.py 自动生成*
