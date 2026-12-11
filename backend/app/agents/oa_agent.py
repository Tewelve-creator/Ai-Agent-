"""OA Agent：制度检索 + 规则校验 + 可选 LLM 审批建议。"""

from __future__ import annotations

import uuid
from typing import Any

from app.schemas.common import TaskResult
from app.services.llm_client import acomplete_json, llm_configured
from app.services.policy_kb import policy_refs_for_flow, search_policies


def _task_id() -> str:
    return f"oa_{uuid.uuid4().hex[:10]}"


def _heuristic_suggest(flow: dict[str, Any]) -> dict[str, Any]:
    flow_type = flow.get("flow_type") or ""
    detail = flow.get("detail") or {}
    content = flow.get("content") or ""
    attachments = flow.get("attachments") or []
    title = flow.get("title") or ""

    checks: list[dict[str, str]] = []
    risks: list[str] = []
    score = 0.78

    required_map: dict[str, list[tuple[str, list[str]]]] = {
        "leave": [
            ("请假类型", ["leave_type", "请假类型", "类型"]),
            ("开始时间", ["start_date", "start_at", "开始时间"]),
            ("结束时间", ["end_date", "end_at", "结束时间"]),
            ("天数", ["days", "天数"]),
        ],
        "reimburse": [
            ("金额", ["amount", "金额"]),
            ("费用类型", ["category", "费用类型", "类型"]),
        ],
        "trip": [
            ("目的地", ["city", "destination", "目的地"]),
            ("天数", ["days", "天数"]),
        ],
        "purchase": [
            ("预算金额", ["budget", "amount", "预算金额", "采购物品"]),
        ],
        "contract": [
            ("对方主体", ["partner", "对方主体", "合同金额"]),
        ],
        "seal": [
            ("用印类型", ["seal_type", "用印文件", "用印类型", "份数"]),
        ],
    }

    def _has_any(keys: list[str]) -> bool:
        for k in keys:
            if k in detail and str(detail.get(k, "")).strip():
                return True
        return False

    for label, keys in required_map.get(flow_type, []):
        ok = _has_any(keys)
        checks.append(
            {
                "item": label,
                "status": "pass" if ok else "missing",
                "message": "已提供" if ok else "材料缺失，建议补充",
            }
        )
        if not ok:
            score -= 0.12

    if attachments:
        checks.append({"item": "附件", "status": "pass", "message": f"已上传 {len(attachments)} 个附件"})
    else:
        checks.append({"item": "附件", "status": "warn", "message": "未上传附件，高风险审批建议补材料"})
        score -= 0.08
        risks.append("缺少附件证明材料")

    amount = None
    for k, v in detail.items():
        if any(x in str(k).lower() for x in ["amount", "budget", "金额", "预算"]):
            try:
                amount = float(str(v).replace(",", "").replace("元", "").strip())
            except ValueError:
                amount = None
    if amount is not None and amount >= 10000:
        risks.append(f"金额较高（约 {amount:.0f}），建议核对预算与审批权限")
        score -= 0.1

    blob = f"{title}\n{content}\n{detail}".lower()
    if any(x in blob for x in ["周五", "节假日", "紧急"]):
        risks.append("时间敏感，可能影响项目排期，建议确认交接")
        score -= 0.05
    if flow_type == "leave" and _has_any(["days", "天数"]):
        days_val = detail.get("days") or detail.get("天数")
        try:
            if int(days_val) >= 3:
                risks.append("请假天数≥3，建议确认工作交接与项目影响")
                score -= 0.03
        except (TypeError, ValueError):
            pass

    # 制度资料查询（本地制度库；RAG 上线后可替换为 /rag/query）
    policy_refs = policy_refs_for_flow(flow, limit=4)
    policy_hits = search_policies(
        query=f"{title} {content}"[:160],
        flow_type=flow_type or None,
        limit=4,
    )
    if policy_hits:
        checks.append(
            {
                "item": "制度检索",
                "status": "pass",
                "message": f"已匹配 {len(policy_hits)} 条制度条款",
            }
        )
    else:
        checks.append(
            {
                "item": "制度检索",
                "status": "warn",
                "message": "未命中专项制度，建议人工核对通用审批权限",
            }
        )
        score -= 0.05

    if not risks:
        risks.append("暂无高风险项，仍需人工复核关键字段")

    score = max(0.2, min(0.95, score))
    missing = [c["item"] for c in checks if c["status"] == "missing"]
    if missing:
        recommendation = "reject"
        comment = f"建议驳回补齐材料：{('、'.join(missing))}。补齐后可重新提交。"
    elif score >= 0.7:
        recommendation = "approve"
        comment = "材料基本齐全，对照制度风险可控，建议同意，并提醒申请人关注后续交接。"
    else:
        recommendation = "transfer"
        comment = "存在一定风险，建议转交上级或相关部门复核后再决定。"

    return {
        "recommendation": recommendation,
        "confidence": round(score, 2),
        "comment": comment,
        "checks": checks,
        "risks": risks,
        "policy_refs": policy_refs,
        "policy_hits": policy_hits,
    }


async def suggest_approval(flow: dict[str, Any]) -> TaskResult:
    base = _heuristic_suggest(flow)
    mode = "heuristic+policy_kb"
    if llm_configured():
        refs_text = "\n".join(base.get("policy_refs") or [])
        data = await acomplete_json(
            "你是 OA 审批助手。必须依据给定制度条款给出建议，禁止编造制度原文。"
            "若材料缺失优先建议 reject；风险中等建议 transfer；材料齐全建议 approve。"
            '输出 JSON：{"recommendation":"approve|reject|transfer","confidence":0-1,'
            '"comment":"...","checks":[{"item":"...","status":"pass|missing|warn","message":"..."}],'
            '"risks":["..."],"policy_refs":["从给定制度中摘抄的引用"]}',
            f"审批单: {flow}\n\n可引用制度:\n{refs_text}",
        )
        if data and data.get("recommendation") in {"approve", "reject", "transfer"}:
            merged_refs = data.get("policy_refs") or []
            if not merged_refs:
                merged_refs = base["policy_refs"]
            base = {
                "recommendation": data["recommendation"],
                "confidence": float(data.get("confidence") or base["confidence"]),
                "comment": str(data.get("comment") or base["comment"]),
                "checks": data.get("checks") or base["checks"],
                "risks": data.get("risks") or base["risks"],
                "policy_refs": merged_refs,
                "policy_hits": base.get("policy_hits") or [],
            }
            mode = "llm+policy_kb"

    return TaskResult(
        task_id=_task_id(),
        agent="oa_agent",
        status="success",
        output={**base, "mode": mode},
        next_action="请人工确认后执行同意/驳回/转交",
    )
