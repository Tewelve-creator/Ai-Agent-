# API 约定

统一前缀：

```text
/api/v1
```

推荐响应：

```json
{
  "code": 0,
  "message": "ok",
  "data": {}
}
```

长任务返回：

```json
{
  "task_id": "task_001",
  "status": "queued"
}
```

Agent 执行结果：

```json
{
  "task_id": "task_001",
  "agent": "rag_agent",
  "status": "success",
  "output": {},
  "artifacts": [],
  "next_action": null
}
```

AI 文本流使用 SSE；多 Agent / Workflow 状态推送预留 WebSocket。
