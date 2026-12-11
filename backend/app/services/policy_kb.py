"""企业制度知识库（日程/OA 共用）。

说明：周生栋 RAG 上线前，用结构化制度条款做「真实可检索」的资料查询；
RAG 可用后由 Agent 优先调用 /api/v1/rag/query，本库作为兜底。
"""

from __future__ import annotations

from typing import Any


# 条款来源标注为内部制度编号，便于演示「有依据」的审批建议
POLICY_DOCS: list[dict[str, Any]] = [
    {
        "id": "HR-LEAVE-2024",
        "title": "员工请假与考勤管理办法",
        "tags": ["leave", "请假", "年假", "病假", "考勤"],
        "clauses": [
            "请假须提前在 OA 提交申请；事假须说明事由，年假优先使用当年额度。",
            "连续请假 ≥3 个工作日，须在申请中注明工作交接人与交接事项。",
            "病假超过 1 天须上传医院证明；未补材料可驳回补件后重提。",
            "节假日前后请假，审批人应核对项目交付节点，必要时转交直接上级。",
        ],
    },
    {
        "id": "FIN-REIMB-2024",
        "title": "费用报销与差旅标准",
        "tags": ["reimburse", "报销", "费用", "发票", "差旅"],
        "clauses": [
            "报销须附合规发票；无票报销原则上不予通过。",
            "单笔报销 ≥5000 元须部门负责人加签；≥10000 元须分管领导审批。",
            "差旅交通与住宿须符合公司差旅标准，超标部分需说明并附审批邮件。",
            "费用发生日与报销提交日间隔超过 60 天，原则上不予受理。",
        ],
    },
    {
        "id": "ADM-TRIP-2024",
        "title": "出差管理制度",
        "tags": ["trip", "出差", "外勤", "客户拜访"],
        "clauses": [
            "出差申请须写明目的地、天数、事由与预计费用。",
            "涉及客户拜访的出差，建议关联日历会议或拜访纪要任务。",
            "跨省出差超过 3 天，需直属上级审批通过后方可订票。",
        ],
    },
    {
        "id": "PUR-2024",
        "title": "采购与预算管理制度",
        "tags": ["purchase", "采购", "预算", "设备"],
        "clauses": [
            "采购申请须明确物品、数量、预算金额与用途。",
            "预算 ≥8000 元须走采购询比价流程，并上传报价材料。",
            "IT 设备类采购须抄送信息化接口人确认型号与兼容性。",
        ],
    },
    {
        "id": "LEGAL-CONTRACT-2024",
        "title": "合同审批与用印规范",
        "tags": ["contract", "seal", "合同", "用印", "公章"],
        "clauses": [
            "合同审批须写明对方主体、金额、期限与核心权利义务摘要。",
            "合同金额 ≥10 万元须法务节点复核；重大排他条款须特别说明。",
            "用印须说明文件名称、份数与用印类型；空白页用印一律禁止。",
            "用印完成后须归档扫描件至合同管理系统。",
        ],
    },
    {
        "id": "MEET-CAL-2024",
        "title": "会议与日程安排规范",
        "tags": ["meeting", "会议", "日程", "calendar", "冲突"],
        "clauses": [
            "创建会议前须做时段冲突检测；冲突时优先改期或缩短时长。",
            "对外会议须写明参会人邮箱并发送会议邀请。",
            "与审批相关的整改会、评审会，建议在日程中关联对应 OA 单号。",
            "工作日会议优先安排在 10:00–12:00 或 14:00–16:00，避开午休。",
        ],
    },
]


def search_policies(
    *,
    query: str = "",
    flow_type: str | None = None,
    limit: int = 6,
) -> list[dict[str, str]]:
    """按关键词 / 流程类型检索制度条款，返回可引用的 policy_refs 结构。"""
    q = (query or "").strip().lower()
    hits: list[dict[str, str]] = []

    for doc in POLICY_DOCS:
        type_hit = bool(flow_type and flow_type in (doc.get("tags") or []))
        tag_hit = any(q and t.lower() in q or q in t.lower() for t in (doc.get("tags") or [])) if q else False
        title_hit = q and q in str(doc.get("title", "")).lower()
        if not (type_hit or tag_hit or title_hit or (not q and not flow_type)):
            # 无 query 且无 type 时：不滥返回；有 type 时只返回匹配类型
            if flow_type and not type_hit:
                continue
            if q and not (tag_hit or title_hit):
                # 再扫条款正文
                clause_hit = any(q in c.lower() for c in doc.get("clauses") or [])
                if not clause_hit:
                    continue

        for clause in doc.get("clauses") or []:
            if q and q not in clause.lower() and not type_hit and not tag_hit and not title_hit:
                continue
            hits.append(
                {
                    "doc_id": str(doc["id"]),
                    "title": str(doc["title"]),
                    "clause": clause,
                    "ref": f"《{doc['title']}》{doc['id']}：{clause}",
                }
            )
            if len(hits) >= limit:
                return hits

    # flow_type 匹配但上面因 q 过滤过严时，回退返回该类型全部条款摘要
    if flow_type and not hits:
        for doc in POLICY_DOCS:
            if flow_type not in (doc.get("tags") or []):
                continue
            for clause in (doc.get("clauses") or [])[:2]:
                hits.append(
                    {
                        "doc_id": str(doc["id"]),
                        "title": str(doc["title"]),
                        "clause": clause,
                        "ref": f"《{doc['title']}》{doc['id']}：{clause}",
                    }
                )
                if len(hits) >= limit:
                    return hits
    return hits[:limit]


def policy_refs_for_flow(flow: dict[str, Any], limit: int = 4) -> list[str]:
    flow_type = str(flow.get("flow_type") or "")
    blob = " ".join(
        [
            str(flow.get("title") or ""),
            str(flow.get("content") or ""),
            str(flow.get("detail") or ""),
        ]
    )
    hits = search_policies(query=blob[:200], flow_type=flow_type or None, limit=limit)
    if not hits:
        hits = search_policies(flow_type=flow_type or None, limit=limit)
    return [h["ref"] for h in hits]
