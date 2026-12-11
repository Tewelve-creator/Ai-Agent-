"""邮件 Agent：摘要 / 分类 / 任务提取 / 智能回复。

LLM 负责理解与生成；无密钥时用规则回退，保证可演示。
统一返回 TaskResult。
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.schemas.common import TaskResult
from app.services.llm_client import acomplete_json, last_llm_error, llm_configured

CATEGORIES = ["客户沟通", "项目交付", "合同商务", "财务相关", "市场活动", "其他"]


def _task_id(prefix: str = "email") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _heuristic_classify(subject: str, body: str) -> tuple[str, float]:
    blob = f"{subject}\n{body}".lower()
    rules = [
        ("合同商务", ["合同", "签约", "协议", "法务", "条款"]),
        ("财务相关", ["报销", "发票", "付款", "预算", "费用", "对账"]),
        ("市场活动", ["活动", "展会", "发布会", "营销", "推广"]),
        ("项目交付", ["交付", "里程碑", "验收", "排期", "迭代", "上线"]),
        ("客户沟通", ["客户", "合作", "演示", "报价", "方案", "咨询", "meeting", "demo"]),
    ]
    for cat, keys in rules:
        if any(k.lower() in blob for k in keys):
            return cat, 0.82
    return "其他", 0.55


def _heuristic_summary(subject: str, sender: str, body: str) -> str:
    """规则摘要：提炼诉求与行动项，避免简单复述原文前几行。"""
    name = sender.split("<")[0].strip() or sender
    text = body or ""
    numbered = re.findall(r"^\s*\d+[\.、]\s*(.+)$", text, flags=re.M)
    action_hints: list[str] = []
    for key, label in [
        ("演示", "安排产品演示"),
        ("会议", "确认会议时间"),
        ("方案", "准备/发送方案材料"),
        ("报价", "提供商务报价"),
        ("确认", "回复确认意见"),
        ("私有化", "说明私有化部署方案"),
        ("合同", "跟进合同条款"),
    ]:
        if key in text and label not in action_hints:
            action_hints.append(label)
    points = [ _plain(x) for x in numbered[:4] ] or action_hints[:3]
    if points:
        return (
            f"{name}发来《{subject}》。核心诉求："
            + "；".join(points)
            + "。建议优先回复关键问题并推进下一步行动。"
        )
    focus = _plain(" ".join(ln.strip() for ln in text.splitlines() if ln.strip())[:180])
    return f"{name}发来《{subject}》。内容概要：{focus}"


def _heuristic_extract(subject: str, sender: str, body: str, attachments: list[str]) -> dict[str, Any]:
    text = f"{subject}\n{body}"
    emails = list(dict.fromkeys(re.findall(r"[\w.+-]+@[\w.-]+\.\w+", text)))
    phones = list(dict.fromkeys(re.findall(r"1[3-9]\d{9}", text)))
    dates = list(
        dict.fromkeys(
            re.findall(
                r"(?:\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?|\d{1,2}月\d{1,2}日|下周[一二三四五六日天]|本周[一二三四五六日天]|明天|后天)",
                text,
            )
        )
    )

    demand_keys = ["功能", "部署", "报价", "方案", "演示", "周期", "安全", "授权", "合同", "交付"]
    demands = []
    for ln in (body or "").splitlines():
        s = ln.strip(" -•*\t")
        if not s:
            continue
        if any(k in s for k in demand_keys) and 4 <= len(s) <= 80:
            demands.append(s)
    if not demands:
        for k in demand_keys:
            if k in text:
                demands.append(f"沟通{k}相关事项")
    demands = list(dict.fromkeys(demands))[:6]

    todo_pat = re.compile(r"(?:请|麻烦|希望|需要|安排|提供|确认|回复)(.{2,40})")
    todos: list[str] = []
    for m in todo_pat.finditer(text):
        item = _plain(m.group(0))
        if 4 <= len(item) <= 60:
            todos.append(item)
    if not todos:
        if any(k in text for k in ["会议", "演示", "demo"]):
            todos.append("安排产品演示会议")
        if any(k in text for k in ["方案", "材料", "报价"]):
            todos.append("准备并发送方案材料")
        if not todos:
            todos.append(f"跟进邮件：{subject[:30]}")
    todos = list(dict.fromkeys(todos))[:6]

    return {
        "sender": sender,
        "subject": subject,
        "emails": emails,
        "phones": phones,
        "dates": dates,
        "demands": demands,
        "todos": todos,
        "attachments": attachments,
        "meeting_hint": any(k in text.lower() for k in ["会议", "演示", "meetup", "demo", "会面"]),
    }


def _heuristic_reply(subject: str, sender: str, extract: dict[str, Any]) -> str:
    name = sender.split("<")[0].strip() or "您好"
    if "@" in name:
        name = name.split("@")[0]
    todos = extract.get("todos") or []
    demands = extract.get("demands") or []
    lines = [
        f"{name}，您好：",
        "",
        f"已收到您关于「{subject}」的邮件，感谢联系。",
    ]
    if demands:
        lines.append("我们已关注您提到的：" + "、".join(demands[:3]) + "。")
    if extract.get("meeting_hint"):
        lines.append("关于演示/会议安排，请告知方便的时间段，我们将尽快确认。")
    if todos:
        lines.append("下一步我们将推进：" + "；".join(todos[:2]) + "。")
    lines.extend(["", "如有补充信息，欢迎随时回复。", "", "此致", "敬礼"])
    return "\n".join(lines)


async def summarize_email(*, subject: str, sender: str, body: str) -> TaskResult:
    mode = "llm" if llm_configured() else "heuristic"
    summary = None
    llm_error = None
    if mode == "llm":
        data = await acomplete_json(
            "你是企业邮件助手。输出 JSON：{\"summary\": \"80-150字中文摘要，概括发件意图、关键诉求与待办，不要逐句复述原文\"}",
            f"发件人: {sender}\n主题: {subject}\n正文:\n{body[:4000]}",
            timeout=45.0,
        )
        if data and isinstance(data.get("summary"), str):
            summary = data["summary"].strip()
        else:
            llm_error = last_llm_error()
    if not summary:
        mode = "heuristic"
        summary = _heuristic_summary(subject, sender, body)
        if llm_configured() and not llm_error:
            llm_error = last_llm_error() or "大模型未返回有效摘要"
    output: dict[str, Any] = {"summary": summary, "mode": mode}
    if llm_error:
        output["llm_error"] = llm_error
    return TaskResult(
        task_id=_task_id("summarize"),
        agent="email_agent",
        status="success",
        output=output,
        next_action="可继续提取关键信息或生成回复",
    )


async def classify_email(*, subject: str, body: str) -> TaskResult:
    mode = "llm" if llm_configured() else "heuristic"
    category, confidence = None, 0.0
    reason = ""
    llm_error = None
    if mode == "llm":
        data = await acomplete_json(
            f"你是邮件分类器。类别只能是 {CATEGORIES} 之一。"
            '输出 JSON：{"category":"...","confidence":0-1,"reason":"..."}',
            f"主题: {subject}\n正文:\n{body[:3000]}",
            timeout=45.0,
        )
        if data and data.get("category") in CATEGORIES:
            category = data["category"]
            confidence = float(data.get("confidence") or 0.75)
            reason = str(data.get("reason") or "")
        else:
            llm_error = last_llm_error()
    if not category:
        mode = "heuristic"
        category, confidence = _heuristic_classify(subject, body)
        reason = reason or "基于关键词规则分类"
        if llm_configured() and not llm_error:
            llm_error = last_llm_error()
    output: dict[str, Any] = {
        "category": category,
        "confidence": confidence,
        "reason": reason,
        "mode": mode,
    }
    if llm_error:
        output["llm_error"] = llm_error
    return TaskResult(
        task_id=_task_id("classify"),
        agent="email_agent",
        status="success",
        output=output,
        next_action="可持久化 category 到邮件记录",
    )


def _merge_dates(*groups: list[str]) -> list[str]:
    """合并 LLM / 规则抽到的日期，保序去重。"""
    seen: set[str] = set()
    out: list[str] = []
    for group in groups:
        for item in group:
            key = (item or "").strip()
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(key)
    return out


async def extract_email(
    *, subject: str, sender: str, body: str, attachments: list[str] | None = None
) -> TaskResult:
    attachments = attachments or []
    mode = "llm" if llm_configured() else "heuristic"
    extracted: dict[str, Any] | None = None
    llm_error = None
    # 规则日期始终从信封正文抓取，保证导入 .eml 也能排期
    heuristic = _heuristic_extract(subject, sender, body, attachments)
    if mode == "llm":
        data = await acomplete_json(
            "你是邮件信息抽取助手。必须从正文提取截止日、会议日等时间。"
            "dates 用原文日期短语，如「8月24日」「2026年8月25日」。"
            "输出 JSON："
            '{"demands":[],"todos":[],"dates":[],"emails":[],"phones":[],"meeting_hint":false}',
            f"发件人: {sender}\n主题: {subject}\n附件: {attachments}\n正文:\n{body[:4000]}",
            timeout=45.0,
        )
        if data:
            extracted = {
                "sender": sender,
                "subject": subject,
                "emails": data.get("emails") or [],
                "phones": data.get("phones") or [],
                "dates": _merge_dates(list(data.get("dates") or []), heuristic.get("dates") or []),
                "demands": data.get("demands") or heuristic.get("demands") or [],
                "todos": data.get("todos") or heuristic.get("todos") or [],
                "attachments": attachments,
                "meeting_hint": bool(data.get("meeting_hint") or heuristic.get("meeting_hint")),
            }
        else:
            llm_error = last_llm_error()
    if not extracted:
        mode = "heuristic"
        extracted = heuristic
        if llm_configured() and not llm_error:
            llm_error = last_llm_error()
    output: dict[str, Any] = {"extract": extracted, "mode": mode}
    if llm_error:
        output["llm_error"] = llm_error
    return TaskResult(
        task_id=_task_id("extract"),
        agent="email_agent",
        status="success",
        output=output,
        next_action="可将 todos 转为日程任务",
    )


async def reply_email(*, subject: str, sender: str, body: str) -> TaskResult:
    """一次模型调用生成回复；失败则规则回退，避免连续两次 LLM 导致前端超时。"""
    mode = "llm" if llm_configured() else "heuristic"
    reply = None
    extracted: dict[str, Any] | None = None
    llm_error = None
    try:
        if mode == "llm":
            data = await acomplete_json(
                "你是商务邮件回复助手。只输出 JSON："
                '{"reply":"完整中文商务回复，含称呼和落款，语气专业得体",'
                '"demands":[],"todos":[],"dates":[],"emails":[],"phones":[],"meeting_hint":false}',
                f"发件人: {sender}\n主题: {subject}\n正文:\n{body[:3500]}",
                timeout=45.0,
            )
            raw_reply = data.get("reply") if data else None
            if isinstance(raw_reply, str) and raw_reply.strip():
                reply = raw_reply.strip()
                extracted = {
                    "sender": sender,
                    "subject": subject,
                    "emails": data.get("emails") or [],
                    "phones": data.get("phones") or [],
                    "dates": data.get("dates") or [],
                    "demands": data.get("demands") or [],
                    "todos": data.get("todos") or [],
                    "attachments": [],
                    "meeting_hint": bool(data.get("meeting_hint")),
                }
            else:
                llm_error = last_llm_error() or "大模型未返回有效回复"
    except Exception as exc:  # noqa: BLE001
        llm_error = str(exc)[:400]
        mode = "heuristic"

    if not extracted:
        extracted = _heuristic_extract(subject, sender, body, [])
    if not reply:
        mode = "heuristic"
        reply = _heuristic_reply(subject, sender, extracted)
        if llm_configured() and not llm_error:
            llm_error = last_llm_error()

    output: dict[str, Any] = {"reply": reply, "extract": extracted, "mode": mode}
    if llm_error:
        output["llm_error"] = llm_error
    return TaskResult(
        task_id=_task_id("reply"),
        agent="email_agent",
        status="success",
        output=output,
        next_action="人工确认后发送",
    )
