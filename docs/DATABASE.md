# 数据库表结构说明

全组共用 PostgreSQL（`ai_agent`），结构由 SQLAlchemy models 统一维护。

## 建表方式

1. **推荐**：启动后端时自动 `create_all`
2. **手动**：在 `backend/` 执行 `python -m scripts.init_db`

## 表清单

| 表名 | 负责人 | 用途 |
|------|--------|------|
| `files` | 公共 | MinIO/本地文件元数据 |
| `tasks` | 公共 | 统一 Agent 任务 / TaskResult |
| `conversations` | 梁孟帅 | AI 助手会话 |
| `messages` | 梁孟帅 | 会话消息 |
| `assistant_tasks` | 梁孟帅 | 会话任务提取 / 任务中心 |
| `ppt_jobs` | 梁孟帅 | PPT 生成任务 |
| `emails` | 张博洋 | 邮件 |
| `calendar_events` | 张博洋 | 日程 |
| `oa_applications` | 张博洋 | OA 申请 |
| `oa_approvals` | 张博洋 | OA 审批记录 |
| `knowledge_bases` | 周生栋 | 知识库 |
| `documents` | 周生栋 | RAG 文档 |
| `chunks` | 周生栋 | 分块 + pgvector |
| `rag_query_logs` | 周生栋 | 问答日志 / 命中率 |
| `browser_runs` | 周生栋 | 浏览器 Agent 历史 |
| `workflows` | 徐宏卓 | 工作流定义 |
| `workflow_runs` | 徐宏卓 | 工作流执行记录 |

Excel / 数据分析：文件走 `files`，分析结果走 `tasks`，不单独建业务表。

## 连接信息（开发环境）

```text
DATABASE_URL=postgresql+asyncpg://ai_agent:ai_agent@localhost:5432/ai_agent
```
