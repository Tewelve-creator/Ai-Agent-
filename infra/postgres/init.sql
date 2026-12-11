-- AI Agent 智能自动化办公系统 · PostgreSQL 初始化
-- Docker 首次启动空库时执行；表结构由 Alembic 迁移管理。

CREATE EXTENSION IF NOT EXISTS vector;

-- 说明：
-- 1. 启动后端前执行 `alembic upgrade head` 创建或升级完整表结构。
-- 2. 本文件保证 pgvector 扩展可用。
-- 3. 全组共用库结构必须一致；禁止手工改公共表却不提交代码。
--
-- 业务表清单（由 models 创建）：
--   公共: files, tasks
--   助手: conversations, messages
--   邮件: emails
--   日程: calendar_events
--   OA:   oa_applications, oa_approvals
--   RAG:  knowledge_bases, documents, chunks, rag_query_logs
--   浏览器: browser_runs
--   工作流: workflows, workflow_runs
--   PPT:  ppt_jobs
