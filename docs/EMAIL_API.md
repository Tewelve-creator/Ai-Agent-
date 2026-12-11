# Email Agent API（张博洋 / 一二期）

前缀：`/api/v1/email`  
普通接口：`{ "code": 0, "message": "ok", "data": {} }`  
AI 接口：统一 `TaskResult`

## 一期接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/email` | 分页列表；`page` `page_size` `folder` `status` `keyword` `category` `source` |
| GET | `/email/{id}` | 邮件详情 |
| POST | `/email` | 新增邮件（导入测试数据 / 回复发送） |
| POST | `/email/import-eml` | 上传一个或多个 `.eml`，用 eml-parser 解析后写入收件箱 |
| PATCH | `/email/{id}` | 更新 `status` / `is_starred` / `folder` / `category` |
| DELETE | `/email/{id}` | 删除邮件；`hard=false` 软删到 trash |
| GET | `/email/{id}/attachments/{index}/download` | 附件下载（MinIO，不可用时本地回退） |

## 二期 AI

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/email/{id}/summarize` | 邮件摘要 |
| POST | `/email/{id}/classify?persist=true` | 智能分类（可写回 category） |
| POST | `/email/{id}/extract` | 需求 / 待办等关键信息提取 |
| POST | `/email/{id}/reply` | 智能回复草稿 |

返回示例：

```json
{
  "task_id": "summarize_xxx",
  "agent": "email_agent",
  "status": "success",
  "output": { "summary": "...", "mode": "heuristic|llm" },
  "artifacts": [],
  "next_action": "..."
}
```

说明：配置 `.env` 中 `LLM_API_KEY` + `LLM_MODEL`（可选 `LLM_BASE_URL`）后走真实 LLM；未配置时自动规则回退，保证可演示。

## folder 取值

`inbox` `starred` `sent` `drafts` `trash` `spam` `archived`

## source 取值

- `demo`：演示模式，展示种子 mock 邮件
- `upload`：真实上传模式，仅展示通过 `.eml` 解析导入的邮件

前端开关切换该参数；两种数据互不覆盖。

## 本地说明

- PostgreSQL 可用时自动连库；否则回退 `email_dev.db`
- 附件优先 MinIO（`localhost:9000`），不可用时写入 `backend/storage/emails/`
- Swagger：http://localhost:8000/docs
