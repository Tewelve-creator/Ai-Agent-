"""创建与收件箱 UAT 邮件（id=48）对应的模拟知识库，供工作流 / 多 Agent RAG 测试。

用法（在 backend 目录）：
  python -m scripts.seed_uat_email_kb
  python -m scripts.seed_uat_email_kb --owner-id <uuid>
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.rag import KnowledgeBase
from app.services import rag_service

# 与邮件 id=48 主题/正文一致的制度与 UAT 资料（模拟知识库原文）
DEFAULT_OWNER_ID = "175035f6-cb78-517e-98fc-cdeef2a0c9af"

KB_NAME = "智办Agent V1.2 UAT与上线制度（模拟）"
KB_CATEGORY = "制度规范"

DOCS: list[tuple[str, str]] = [
    (
        "V1.2_UAT测试清单.txt",
        """智办Agent平台 V1.2 UAT测试清单（与收件箱邮件 id=48 对应）

发布目标：2026年8月28日前完成 V1.2（邮件Agent / 日程Agent / OA协同增强）上线。
为确保上线质量与客户演示口径一致，请各角色按本清单完成 UAT 并签字确认。

一、版本范围（In Scope）
1. 邮件模块：.eml 批量入库、意图识别（会议/报价/咨询）、一键生成日程草稿、人工确认后写回。
2. 日程模块：冲突检测、会议室资源查询、会议纪要草稿生成、ICS 导出。
3. OA模块：请假/报销/采购等单据的草稿生成、字段校验、流程引擎对接（只读查询 + 草稿提交）。
4. 管控部分：自然语言任务路由到专业 Agent，失败时给出人工接管提示。

二、本版本不包含（Out of Scope，规划 V1.3）
- 自动部署与多租户知识库物理隔离
- 工作流断点续跑高级编排
- 浏览器 Agent 生产级抓取

三、UAT 环境与账号
- 环境地址：https://uat-office.huaxin-tech.com
- 测试账号由测试经理统一发放（业务验收账号 / 只读审计账号）
- 禁止使用真实客户数据，仅使用脱敏样例

四、签字角色
徐宏卓（工作流/多Agent）、张博洋（邮件）、周生栋（RAG/浏览器）、王瑞（Excel）、梁孟帅（PPT）。
各模块负责人需在缺陷关闭后于 UAT 清单上签字确认。""",
    ),
    (
        "上线准入标准.txt",
        """智办Agent V1.2 上线准入标准（公司制度摘要）

一、缺陷门槛
- P0/P1 缺陷：必须全部关闭，不允许带缺陷上线。
- P2 缺陷：需有明确规避方案并经产品负责人书面确认。
- P3 及以下：可带入已知问题清单，但需在发布说明中披露。

二、UAT 通过标准
- 核心路径（邮件入库→理解→回复草稿→人工审核→归档）全流程至少 3 次成功。
- RAG 检索在制度/FAQ 知识库命中率 ≥ 80%（抽样 20 问）。
- 工作流人工审核节点暂停/恢复/幂等续跑验证通过。

三、上线窗口
- 计划上线日：2026-08-28 22:00–24:00（维护窗口）
- 回滚预案：保留 V1.1 镜像，30 分钟内可回退

四、签字与归档
- 产品、研发、测试、运维四方签字后，方可提交变更单。
- 邮件主题含「UAT测试清单」「上线准入确认」的往来，归档至项目交付文件夹。""",
    ),
    (
        "缺陷修复与回复话术.txt",
        """UAT 缺陷修复确认 — 邮件回复参考（知识库 FAQ）

客户/内部邮件常见问法：
「请确认 V1.2 UAT 清单缺陷是否已修复，何时可以上线？」

标准回复要点：
1. 已收到《V1.2 UAT测试清单》与上线准入确认请求。
2. 当前 P0/P1 缺陷状态：（按实际填写）已关闭 / 修复中。
3. 邮件、日程、OA、工作流、RAG 等 In Scope 模块均已按清单完成 UAT。
4. 建议上线窗口：2026-08-28 维护时段；如需调整请说明期望时间，我们将尽快确认。
5. 请各模块负责人在 UAT 清单上签字并回复本邮件。

关联邮件示例主题：
「智办Agent平台《V1.2 UAT测试清单》缺陷修复与上线准入确认，请签字」

关键词：UAT、缺陷修复、上线准入、签字确认、V1.2、邮件Agent、日程Agent、OA协同""",
    ),
    (
        "邮件模块验收要点.txt",
        """邮件 Agent V1.2 验收要点（与 UAT 邮件 In Scope 第1条对应）

功能清单：
- .eml / .msg 导入与批量入库
- 意图识别：会议邀约、报价咨询、一般咨询、投诉
- 与日程 Agent 联动：识别会议意图后生成 ICS 草稿
- 与 RAG 联动：报价/制度类问题检索知识库后生成回复草稿
- 人工审核：工作流 human_review 节点暂停，草稿写入邮件「草稿箱」
- 审核通过后发送或归档

验收用例：
1. 导入 UAT 清单邮件（.eml），验证主题/正文解析正确
2. 触发「检索公司制度并起草回复」类任务，RAG 命中制度库
3. 人工驳回后修改草稿，幂等 resume 不重复发送

负责人：张博洋（邮件模块）；协同：徐宏卓（工作流编排）""",
    ),
]


async def seed(owner_id: str) -> int:
    async with SessionLocal() as db:
        existing = await db.scalar(
            select(KnowledgeBase).where(
                KnowledgeBase.owner_id == owner_id,
                KnowledgeBase.name == KB_NAME,
            )
        )
        if existing:
            kb_id = existing.id
            print(f"KB already exists: {KB_NAME} ({kb_id})")
        else:
            kb = await rag_service.create_knowledge_base(
                db,
                name=KB_NAME,
                description="与收件箱 UAT 邮件（id=48）对应的模拟制度/UAT 知识库，供 RAG 与工作流测试",
                category=KB_CATEGORY,
                owner_id=owner_id,
            )
            kb_id = kb["id"]
            print(f"Created KB: {KB_NAME} ({kb_id})")

        for filename, content in DOCS:
            docs = await rag_service.list_documents(db, kb_id, owner_id)
            if any(d["filename"] == filename for d in docs):
                print(f"  Skip existing: {filename}")
                continue
            doc = await rag_service.upload_and_ingest(
                db,
                kb_id,
                filename,
                content.encode("utf-8"),
                owner_id=owner_id,
            )
            print(f"  Ingested: {filename} -> {doc['id']} ({doc['chunk_count']} chunks)")

        result = await rag_service.retrieve(
            db,
            "V1.2 UAT测试清单 缺陷修复 上线准入",
            knowledge_base_id=kb_id,
            top_k=5,
            search_mode="hybrid",
            owner_id=owner_id,
        )
        hits = len(result.get("items") or [])
        print(f"\nTest retrieve hits: {hits}")
        for item in (result.get("items") or [])[:3]:
            print(f"  [{item['score']}] {item['filename']}: {item['snippet'][:72]}...")

        print(f"\nWorkflow RAG node: kb_scope=policy 或 default 均可命中")
        print(f"knowledge_base_id = {kb_id}")
        print(f"owner_id = {owner_id}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed UAT email matching knowledge base")
    parser.add_argument("--owner-id", default=DEFAULT_OWNER_ID, help="Target owner UUID")
    args = parser.parse_args()
    return asyncio.run(seed(args.owner_id.strip()))


if __name__ == "__main__":
    sys.exit(main())
