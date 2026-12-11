# 日程 / OA 接口（张博洋 / 一二期）

## 日程 `/api/v1/calendar`

### 一期
- GET `` 列表（start/end/event_type/keyword）
- GET `/{id}` 详情
- POST `` 创建
- PATCH `/{id}` 更新
- DELETE `/{id}` 删除
- POST `/check-conflict` 规则冲突检测（时间区间重叠）

### 二期 AI（TaskResult）
- POST `/suggest-slot` body: `{ day, duration_minutes?, title_hint? }`  
  Python 扫描空闲档 + 可选 LLM 排序解释
- POST `/ai-create` body: `{ text, base_day?, auto_create? }`  
  自然语言解析日程；`auto_create=true` 时直接落库

### 跨模块：会议列表（梁孟帅 Assistant「总结今天的会议」）

- **GET** `/api/v1/calendar/meetings`
- **鉴权**：无。与现有 calendar 接口一致，同后端直连即可；**不需要** `X-Owner-Ticket`
- **Query**
  - `start_date`（可选）`YYYY-MM-DD`，含当天 00:00
  - `end_date`（可选）`YYYY-MM-DD`，含当天 23:59:59
  - `status`（可选）`upcoming` | `ongoing` | `completed`
- **响应**

```json
{
  "code": 0,
  "message": "ok",
  "data": [
    {
      "id": "meeting-123",
      "title": "产品迭代周会",
      "start_time": "2026-08-20T14:00:00+00:00",
      "end_time": "2026-08-20T15:30:00+00:00",
      "participants": ["张伟", "李娜"],
      "content": "会议标题：...\n时间：...\n地点：...\n参会人：...\n\n会议记录：\n...",
      "status": "completed",
      "location": "A301会议室",
      "event_type": "team"
    }
  ]
}
```

- **content 说明**：包含完整可总结文本（标题/时间/地点/参会人 + `description` 纪要）。若日程未填描述，会给出占位说明，仍可被摘要。
- **今日会议示例**：`GET /api/v1/calendar/meetings?start_date=2026-08-21&end_date=2026-08-21`

#### 给梁孟帅的确认答复

| 问题 | 答复 |
|------|------|
| 1. 接口端点与参数 | `GET /api/v1/calendar/meetings`，参数 `start_date` / `end_date` / `status`，格式如上 |
| 2. 认证 | **不需要** `X-Owner-Ticket`；同服务内 httpx 调 `http://localhost:8000` 即可 |
| 3. content | **有完整可总结文本**（结构化字段 + 会议记录段），不只是标题 |
| 4. 实现时间 | **已就绪**，可直接对接 |

## OA `/api/v1/oa`

### 一期
- GET `` 列表（scope/todo|mine|done|cc，flow_type/status/keyword/分页）
- GET `/{id}` 详情
- POST `` 发起申请
- POST `/{id}/action` 同意/驳回/转交

### 二期 AI（TaskResult）
- POST `/{id}/ai-suggest` AI 审批建议（材料检查 / 风险 / recommend）

未配置 LLM 时使用规则引擎回退；配置 `LLM_API_KEY` + `LLM_MODEL` 后自动升级。
