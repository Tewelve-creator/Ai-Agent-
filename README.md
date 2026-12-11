# AI Agent 智能自动化办公系统模板

面向 5 人小组协作的前后端分离模板，按当前项目原型拆分为：

- 梁孟帅：主页 / AI 办公助手 / PPT Agent
- 张博洋：邮件 Agent / 日程管理 / OA 办公管理
- 周生栋：AI 知识库 RAG / 浏览器 Agent
- 徐宏卓：工作流管理 / 多 Agent 协同
- 王瑞：Excel Agent / 数据分析

## 1. 技术栈

### Frontend
- React + TypeScript + Vite
- Ant Design
- Tailwind CSS
- Zustand
- TanStack Query
- Axios
- ECharts
- React Flow (`@xyflow/react`)

### Backend
- FastAPI
- SQLAlchemy
- PostgreSQL + pgvector
- Redis
- MinIO
- LangChain + LangGraph
- Pandas / openpyxl
- python-pptx

## 2. 目录

```text
ai-agent-office-template/
├─ frontend/
├─ backend/
├─ miniprogram/          # 微信小程序（打卡 + 任务 同 App）
├─ infra/
├─ docs/
├─ docker-compose.yml
└─ .env.example
```

## 3. 启动基础设施

```bash
cp .env.example .env
docker compose up -d
```

Windows PowerShell：

```powershell
Copy-Item .env.example .env
docker compose up -d
```

## 4. 启动后端

```bash
cd backend
python -m pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

接口文档：

```text
http://localhost:8000/docs
```

健康检查：

```text
GET http://localhost:8000/api/v1/health
```

## 5. 启动前端

```bash
cd frontend
npm install
npm run dev
```

前端：

```text
http://localhost:5173
```

## 6. 开发原则

1. 每个人只维护自己业务域中的 page / api / service / agent。
2. 跨模块调用必须走统一后端接口，不直接 import 其他成员业务代码。
3. 所有 Agent 对外统一返回 `TaskResult`。
4. AI 计算与确定性计算分离：LLM 做理解、规划、解释；Python 做真实数据计算。
5. 第三阶段由工作流 / 多 Agent 统一编排各模块。

## 7. 身份与迁移约束

- 邮箱登录成功后由后端签发 `owner_id + owner ticket`，前端不得自行生成登录 token。
- 邮件、日历、OA、RAG、文件与工作流资源必须按 `owner_id` 校验所有权。
- `account_email` 仅用于页面展示和邮件元数据，不能作为授权依据。
- 生产环境启动前必须执行 `alembic upgrade head`；应用启动过程不会修改生产数据库结构。

## 8. 微信小程序

见 [`miniprogram/README.md`](./miniprogram/README.md)。

- **一个小程序工程**：人脸打卡与任务总线同 App，分组改不同目录。
- 微信开发者工具导入 `miniprogram/`；联调需后端 `8000` 已启动。
