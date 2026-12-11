# 五人模块边界

| 成员 | 模块 | API 前缀 |
|---|---|---|
| 梁孟帅 | 首页、AI办公助手、PPT Agent | `/assistant` `/ppt` |
| 张博洋 | 邮件Agent、日程管理、OA办公管理 | `/email` `/calendar` `/oa` |
| 周生栋 | RAG、浏览器Agent | `/rag` `/browser` |
| 徐宏卓 | 工作流、多Agent协同 | `/workflow` `/agents` |
| 王瑞 | Excel Agent、数据分析 | `/excel` `/data` |

## 公共约定

跨成员调用只通过 API / Tool Contract：

```json
{
  "task_id": "task_xxx",
  "agent": "excel_agent",
  "status": "success",
  "output": {},
  "artifacts": [],
  "next_action": null
}
```
