# 多 Agent 询价综合任务 — 逐步代码与接口（答辩讲稿）

> **任务原文**：理解客户询价邮件诉求，检索产品报价与交付条款知识，再对照销售表格核对库存/区域业绩是否支持承诺，最后输出：可对外回复草稿 + 内部风险提示三条。  
> **核心文件**：`backend/app/agents/orchestrator/graph.py`  
> **入口接口**：`POST /api/v1/agents/run`

---

## 〇、总览：一句话讲清

```
前端填 task + email_id + file_id
  → POST /agents/run
  → LangGraph：planner → executor
  → executor 依次：邮件Agent → RAG Agent → Excel Agent
  → 识别询价综合任务 → synthesis 综合合成
  → 写入邮件草稿箱 [多Agent草稿]
  → 返回日志 / 拓扑 / 最终输出
```

---

## 一、LangGraph 骨架（两个节点）

```633:640:backend/app/agents/orchestrator/graph.py
def build_orchestrator():
    graph = StateGraph(OrchestratorState)
    graph.add_node("planner", planner)
    graph.add_node("executor", executor)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", END)
    return graph.compile()
```

**答辩口播**：图骨架预先固定为「规划器 → 执行器」；真正选哪些 Agent、怎么调用，由运行时状态和任务内容动态决定。

---

## 二、入口：接收任务

```1363:1381:backend/app/agents/orchestrator/graph.py
    graph = build_orchestrator()
    final = graph.invoke(
        {
            "task": task,
            ...
            "file_id": file_id or "",
            "email_id": email_id,
            ...
        }
    )
```

| 入参 | 含义 | 询价场景示例 |
|------|------|-------------|
| `task` | 自然语言任务 | 图中那段「理解客户询价邮件…」 |
| `email_id` | 询价邮件 ID | 如 `72` |
| `file_id` | 销售 Excel ID | 上传后返回的 file_id |

**接口**：`POST /api/v1/agents/run`

---

## 三、步骤 1：planner 规划器 — 选 Agent

```153:179:backend/app/agents/orchestrator/graph.py
def planner(state: OrchestratorState) -> dict[str, Any]:
    task = state["task"]
    selected = _pick_agents_llm(task)   # 优先大模型规划
    planner_source = "llm"
    if not selected:
        selected = _pick_agents(task)   # 失败则关键词规则兜底
        planner_source = "rules"
    ...
    return {
        "plan": plan,
        "selected_agents": selected,
        ...
    }
```

询价任务关键词会命中：

| 关键词 | 选出的 Agent |
|--------|-------------|
| 邮件 / 询价 / 客户 / 回复草稿 | `email_agent` |
| 知识 / 报价 / 条款 / 交付 / 检索 | `rag_agent` |
| 表格 / 销售 / 库存 / 业绩 / 核对 | `excel_agent` |

**输出**：`selected_agents = [邮件Agent, RAG Agent, Excel Agent]`

**答辩口播**：规划器只拆任务、选队员，不干活；选完交给执行器。

---

## 四、步骤 2：executor 执行器 — 按序真实调用

```504:534:backend/app/agents/orchestrator/graph.py
    for agent in selected:
        agent_id = agent["id"]
        if agent_id == "email_agent":
            email_out = _call_email(state, agent, logs)
        elif agent_id == "rag_agent":
            rag_out = _call_rag(state, agent, logs)
        elif agent_id == "excel_agent":
            excel_out = _call_excel(state, agent, logs)
```

下面按 **先邮件 → 再知识库 → 再销售表** 展开。

---

### 4.1 邮件 Agent — 理解询价邮件

```404:425:backend/app/agents/orchestrator/graph.py
        extract_payload = email_client.extract_email(int(email_id), owner_id=owner_id)
        ...
        reply_payload = email_client.reply_email(int(email_id), owner_id=owner_id)
        ...
        return {
            "status": "success",
            "email_id": int(email_id),
            "extract": extract_data,
            "draft": draft,
            "subject": subject,
        }
```

| 调用 | 接口 | 作用 |
|------|------|------|
| `email_client.extract_email` | `POST /api/v1/email/{id}/extract` | 提取客户诉求（邮件 Agent extract） |
| `email_client.reply_email` | `POST /api/v1/email/{id}/reply` | 生成初步回复草稿（邮件 Agent reply） |

**产出**：客户诉求摘要 + 初步回复草稿。

**答辩口播**：先读这封询价邮件，搞清楚客户要什么，并生成一版初稿。

---

### 4.2 RAG Agent — 检索报价与交付条款

```450:460:backend/app/agents/orchestrator/graph.py
        scope = "pricing" if _is_inquiry_combo_task(task) else "default"
        kb_id = rag_client.resolve_knowledge_base_id(scope, owner_id=owner_id or None)
        ...
        data = rag_client.search(
            question=question,
            knowledge_base_id=kb_id,
            top_k=5,
            owner_id=owner_id or None,
        )
```

| 调用 | 接口 | 作用 |
|------|------|------|
| `resolve_knowledge_base_id("pricing")` | `GET /api/v1/rag/knowledge-bases` | 匹配「报价」类知识库 |
| `rag_client.search` | `POST /api/v1/rag/search` | 检索报价、折扣、交付条款 |

询价任务检索词示例：`标准版席位年费报价 30席折扣 交付周期 条款`

**产出**：命中的报价/交付条款片段（`items`、`hit_count`）。

**答辩口播**：再去报价知识库找官方口径，避免凭空报价。

---

### 4.3 Excel Agent — 对照销售表

```216:220:backend/app/agents/orchestrator/graph.py
    result = excel_ppt_client.excel_agent(
        owner_id=owner_id,
        action="insight",
        params={"file_id": file_id},
    )
```

| 调用 | 接口 | 作用 |
|------|------|------|
| `excel_ppt_client.excel_agent` | `POST /api/v1/excel/agent`（`action=insight`） | 分析销售库存、区域业绩 |

**产出**：表格洞察（行数、列数、区域/库存等事实），用于判断「能不能承诺」。

**答辩口播**：最后对照销售表，看华东库存、业绩能不能支撑客户要的交付承诺。

---

## 五、步骤 3：识别询价综合任务

```896:902:backend/app/agents/orchestrator/graph.py
def _is_inquiry_combo_task(task: str) -> bool:
    has_email = any(k in text for k in ("邮件", "询价", "客户", "回复草稿"))
    has_rag = any(k in text for k in ("知识", "报价", "条款", "交付", "检索", "rag", "制度"))
    has_excel = any(k in text for k in ("表格", "excel", "销售", "库存", "业绩", "对照", "核对", "承诺"))
    return has_email and has_rag and has_excel
```

任务同时含邮件 + 知识 + 表格三类关键词 → 进入 **综合合成**，而不是简单拼接摘要。

---

## 六、步骤 4：synthesis 综合合成

```588:594:backend/app/agents/orchestrator/graph.py
    if _is_inquiry_combo_task(task):
        inquiry_pack = _synthesize_inquiry_response(
            task=task,
            email_out=email_out,
            rag_out=rag_out,
            excel_out=excel_out,
        )
```

```905:941:backend/app/agents/orchestrator/graph.py
def _synthesize_inquiry_response(...):
    """汇总：对外回复草稿 + 内部风险提示三条。"""
    # 1) 邮件：客户诉求、主题、初稿
    # 2) RAG：报价条款片段 → 写入对外草稿口径
    # 3) Excel：是否真实核对 → 写入内部风险
    ...
    return {
        "external_draft": ...,
        "internal_risks": [风险1, 风险2, 风险3],
        "summary_text": ...,
    }
```

| 输入源 | 用在哪 |
|--------|--------|
| `email_out` | 客户诉求、邮件主题、初稿 |
| `rag_out` | 报价/交付条款 → 对外口径 |
| `excel_out` | 库存/业绩是否支撑 → 内部风险 |

**两类产出**：

1. **可对外回复草稿** — 给客户看  
2. **内部风险提示 3 条** — 给销售/商务看（如表格未真实核对、RAG 未命中、需升级审批等）

**答辩口播**：三个 Agent 各干各的，最后由编排层做「综合决策」，不是简单把三段文字拼起来。

---

## 七、步骤 5：落草稿箱

```1399:1407:backend/app/agents/orchestrator/graph.py
    draft_email_id = _persist_collaboration_draft(
        task_id=task_id,
        owner_id=owner_id or "",
        inquiry_synthesis=inquiry_synthesis,
        email_result=email_result,
        summary=summary,
        source_email_id=resolved_email_id,
        logs=logs,
    )
```

| 调用 | 接口 | 作用 |
|------|------|------|
| `create_multi_agent_review_draft` | `POST /api/v1/email` | 写入草稿箱，标记 `[多Agent草稿]` |

前端可跳转：`/email?folder=drafts&id={draft_email_id}`

---

## 八、接口调用链一览（答辩黑板可画）

```
POST /agents/run
 │
 ├─ LangGraph planner
 │     └─ 选 email_agent / rag_agent / excel_agent
 │
 └─ LangGraph executor
       ├─ 邮件Agent
       │     POST /email/{id}/extract
       │     POST /email/{id}/reply
       ├─ RAG Agent
       │     GET  /rag/knowledge-bases   （解析 pricing）
       │     POST /rag/search
       ├─ Excel Agent
       │     POST /excel/agent  action=insight
       ├─ _synthesize_inquiry_response
       │     → 对外草稿 + 内部风险×3
       └─ create_multi_agent_review_draft
             POST /email  → 草稿箱
```

---

## 九、答辩 60 秒口播

> 这个最复杂的询价任务，入口是 `POST /agents/run`，传入任务描述、邮件 ID、销售表 file_id。  
> LangGraph 固定两节点：规划器先根据任务选邮件、RAG、Excel 三个 Agent；执行器按顺序真实调用——先 `extract+reply` 理解询价邮件，再按 pricing 范围 `search` 检索报价条款，再调 Excel `insight` 核对库存业绩。  
> 任务被识别为「邮件+知识+表格」综合任务后，编排层做 synthesis：合成可对外回复草稿和内部风险三条，最后写入邮件草稿箱。  
> 整条链路不是 mock，而是通过编排层 HTTP 调用各成员模块真实 API。

---

## 十、前端怎么触发（答辩可演示）

```78:91:frontend/src/pages/MultiAgent/index.tsx
  const handleRun = async () => {
    const text = task.trim();
    ...
    const res = await runMultiAgentTask(text, {
      file_id: fileId.trim() || null,
      email_id: emailId.trim() ? Number(emailId.trim()) : null
    });
```

前端 `/multi-agent` 页填入三样东西后点「开始协同」：

| 字段 | 对应后端 |
|------|---------|
| 任务描述 `task` | `body.task` |
| 邮件 ID `emailId` | `body.email_id` |
| 文件 ID `fileId` | `body.file_id` |

返回后前端展示：**执行计划、协同拓扑、时间线、执行日志、最终输出**；若有 `draft_email_id` 则跳转草稿箱。

---

## 十一、API 层完整入口

```41:65:backend/app/api/v1/endpoints/agents.py
@router.post("/run")
async def run_agent_task(body: AgentTask, owner_id: str = Depends(get_owner_id), ...):
    ...
    result = await run_in_threadpool(
        run_multi_agent_task,
        body.task,
        owner_id=owner_id,
        file_id=(body.file_id or "").strip() or None,
        email_id=body.email_id,
    )
```

**请求示例**：

```json
POST /api/v1/agents/run
{
  "task": "理解客户询价邮件诉求，检索产品报价与交付条款知识，再对照销售表格核对库存/区域业绩是否支持承诺，最后输出：可对外回复草稿 + 内部风险提示三条。",
  "email_id": 72,
  "file_id": "your-excel-file-id"
}
```

**关键返回字段**：

| 字段 | 含义 |
|------|------|
| `output.selected_agents` | 实际选中的 Agent 列表 |
| `output.logs` | 逐步执行日志 |
| `output.inquiry_synthesis.external_draft` | 对外回复草稿 |
| `output.inquiry_synthesis.internal_risks` | 内部风险 3 条 |
| `output.draft_email_id` | 草稿箱邮件 ID |
| `output.expected_outputs` | 最终输出 + deep link |

---

## 十二、规则兜底：为什么一定能选出 3 个 Agent

询价任务文本同时含「邮件 / 报价 / 表格 / 核对」等词，会命中 `_pick_agents()`：

```62:73:backend/app/agents/orchestrator/graph.py
    if any(k in text for k in ("邮件", "email", "回复", "收件")):
        add("email_agent")
    if any(k in text for k in ("知识", "rag", "检索", "文档", "制度", "报价", "条款", "交付")):
        add("rag_agent")
    if any(k in text for k in ("excel", "表格", "销售数据", "统计表", "销售表")):
        add("excel_agent")
    ...
    if any(k in text for k in ("询价", "客户邮件", "询价邮件")):
        add("email_agent")
```

即使 LLM 规划失败，规则兜底仍会选出 **email + rag + excel**。

---

## 十三、各步骤「输入 → 输出」数据流

| 步骤 | 函数 | 输入 | 输出变量 | 关键字段 |
|------|------|------|---------|---------|
| 0 | `run_multi_agent_task` | task, email_id, file_id | state | 初始上下文 |
| 1 | `planner` | task | selected_agents | 3 个 Agent |
| 2a | `_call_email` | email_id | email_out | extract, draft, subject |
| 2b | `_call_rag` | task | rag_out | items, hit_count |
| 2c | `_call_excel` | file_id | excel_out | facts, sections |
| 3 | `_is_inquiry_combo_task` | task | bool | 是否综合询价 |
| 4 | `_synthesize_inquiry_response` | 三源结果 | inquiry_pack | external_draft, internal_risks |
| 5 | `_persist_collaboration_draft` | inquiry_pack | draft_email_id | 草稿箱 ID |

---

## 十四、synthesis 内部风险 3 条怎么生成

```956:982:backend/app/agents/orchestrator/graph.py
    risks: list[str] = []
    if excel_out.get("mock") or excel_out.get("status") != "success":
        risks.append("销售表格未真实核对...")
    else:
        risks.append(f"已对照销售表（{rows} 行 × {cols} 列）核对：...")

    if rag_out.get("status") != "success" or hit_count < 1:
        risks.append("知识库未命中有效报价/交付条款...")
    else:
        risks.append(f"RAG 已命中 {hit_count} 条条款，但仍需二次对齐...")

    if email_out.get("status") != "success":
        risks.append("未能解析真实询价邮件...")
    else:
        risks.append(f"客户邮件主题「{subject}」若含加急交付...需升级审批...")
```

**答辩要点**：风险不是写死的，而是根据 **Excel 是否真实核对、RAG 是否命中、邮件是否解析成功** 动态生成。

---

## 十五、草稿箱写入细节

```1281:1290:backend/app/agents/orchestrator/graph.py
        created = email_client.create_multi_agent_review_draft(
            subject=envelope["subject"],
            sender=envelope["sender"],
            recipients=envelope["recipients"],
            body=body,   # 含对外草稿 + 内部风险 + 汇总
            task_id=task_id,
            source_email_id=source_email_id,
            ...
        )
```

- 主题前缀：`[多Agent草稿]`
- 分类：`multi_agent_draft`
- 正文包含：对外草稿 + 内部风险提示 + 执行摘要

---

## 十六、逐步答辩口播（2 分钟版，可照着讲）

**第 1 步（10 秒）— 任务入口**  
「用户在多 Agent 页输入这段任务，并带上询价邮件 ID 和销售表 file_id，前端调 `POST /agents/run`。」

**第 2 步（15 秒）— 规划器**  
「LangGraph 先跑 planner。大模型可用时用 LLM 选 Agent，否则用关键词规则。询价任务会选出邮件、RAG、Excel 三个 Agent。」

**第 3 步（20 秒）— 读邮件**  
「executor 第一步调 `_call_email`：先 `POST /email/{id}/extract` 提取客户诉求，再 `POST /email/{id}/reply` 生成初稿。这一步回答：客户到底要什么。」

**第 4 步（20 秒）— 查知识库**  
「第二步 `_call_rag`：识别为询价任务后自动用 pricing 范围匹配报价库，再 `POST /rag/search` 检索标准版报价、折扣、交付条款。」

**第 5 步（20 秒）— 对销售表**  
「第三步 `_call_excel`：调 `POST /excel/agent`，action=insight，分析库存和区域业绩，判断能不能支持对外承诺。」

**第 6 步（20 秒）— 综合合成**  
「三步结果不会简单拼接。`_is_inquiry_combo_task` 识别为询价综合任务后，`_synthesize_inquiry_response` 合成两类输出：给客户看的对外草稿，给内部看的风险三条。」

**第 7 步（15 秒）— 落草稿箱**  
「最后 `_persist_collaboration_draft` 写入邮件草稿箱，前端可跳转查看，也可 deep link 回 RAG、Excel 核对依据。」

---

## 十七、评委追问预备

| 问题 | 怎么答 |
|------|--------|
| 是 mock 吗？ | 传了 email_id/file_id 就真实调各模块 API；缺 ID 才降级 mock，风险里会写明 |
| 和工作流区别？ | 工作流是固定画布节点链+人工审核卡点；多 Agent 是动态选 Agent+综合 synthesis |
| 为什么需要 synthesis？ | 单 Agent 各出一段不够，询价要同时给出对外口径和内部风控 |
| 代码在哪？ | 编排全在 `graph.py`：planner / executor / _call_* / _synthesize_* |

---

## 十八、演示前检查

- [ ] 已导入询价邮件，记下 `email_id`
- [ ] 已上传报价知识库（pricing）
- [ ] 已上传销售 Excel，记下 `file_id`
- [ ] 任务描述含「邮件 + 知识/报价 + 表格/核对」三类关键词
- [ ] 协同完成后草稿箱有 `[多Agent草稿]`
- [ ] 最终输出含「可对外回复草稿」和「内部风险提示」

---

*文件路径：`aioffice-system/docs/多Agent询价综合_逐步代码讲稿.md`*
