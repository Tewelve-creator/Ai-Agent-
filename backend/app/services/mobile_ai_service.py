"""移动端轻量 AI：一句话交办解析 + 待审改稿建议。

有 LLM 密钥时走模型；否则规则回退，保证演示不断。
"""

from __future__ import annotations

import re
from typing import Any

from app.services.llm_client import acomplete_json, llm_configured

# 小程序侧 AI 请求约 20s；模型超过预算则规则回退，避免一直转圈
_MOBILE_LLM_BUDGET_SEC = 8.0


async def _llm_json_or_none(system: str, user: str) -> dict[str, Any] | None:
    try:
        return await acomplete_json(
            system, user, timeout=_MOBILE_LLM_BUDGET_SEC
        )
    except Exception:
        return None

_PRIORITY_WORDS = {
    "urgent": ("紧急", "加急", "立刻", "马上", "务必", "今天必须", "asap"),
    "high": ("尽快", "优先", "重要", "今日", "今天", "今天下班前"),
    "low": ("不急", "有空", "下周", "随便"),
}

_DUE_PATTERNS = (
    (re.compile(r"(\d+)\s*小时"), lambda m: float(m.group(1))),
    (re.compile(r"半天"), lambda _m: 4.0),
    (re.compile(r"今天|今日|下班前"), lambda _m: 4.0),
    (re.compile(r"明天"), lambda _m: 24.0),
    (re.compile(r"本周|这周"), lambda _m: 48.0),
)


def _detect_priority(text: str) -> str:
    lower = text.lower()
    for level, words in _PRIORITY_WORDS.items():
        if any(w in text or w in lower for w in words):
            return level
    return "normal"


def _detect_due_hours(text: str, priority: str) -> float:
    for pattern, fn in _DUE_PATTERNS:
        m = pattern.search(text)
        if m:
            return max(0.5, min(168.0, float(fn(m))))
    return {"urgent": 2.0, "high": 4.0, "low": 48.0}.get(priority, 8.0)


def _detect_assignee(text: str) -> str:
    m = re.search(r"(?:交给|给|指派|交办给)\s*([^\s，,。；;]{2,12})", text)
    if m:
        name = m.group(1).strip("给到的人")
        if name and name not in ("下属", "同事", "专员", "团队"):
            return name
    for label in ("小李", "销售专员", "一线专员", "客服"):
        if label in text:
            return label
    return "销售专员"


def _heuristic_parse_dispatch(utterance: str) -> dict[str, Any]:
    text = re.sub(r"\s+", " ", (utterance or "").strip())
    priority = _detect_priority(text)
    due_hours = _detect_due_hours(text, priority)
    assignee = _detect_assignee(text)

    title = text
    for noise in (
        "帮我",
        "麻烦",
        "请",
        "一下",
        "交给下属",
        "交办给下属",
        "交办",
        "派给",
    ):
        title = title.replace(noise, "")
    title = re.sub(r"^(把|将)", "", title.strip())
    title = title.strip(" ，,。；;") or text[:40]
    if len(title) > 48:
        title = title[:46].rstrip() + "…"

    description = (
        f"交办原话：{text}\n"
        f"经办人：{assignee}\n"
        f"建议时限：{due_hours:g} 小时内完成；优先关注结果回传。"
    )
    return {
        "title": title,
        "description": description,
        "assignee_label": assignee,
        "priority": priority,
        "due_hours": due_hours,
        "hints": [
            f"优先级别：{priority}",
            f"建议时限：{due_hours:g}h",
            f"经办：{assignee}",
        ],
        "mode": "heuristic",
    }


async def parse_dispatch_utterance(utterance: str) -> dict[str, Any]:
    base = _heuristic_parse_dispatch(utterance)
    if not llm_configured():
        return base

    data = await _llm_json_or_none(
        "你是企业办公交办助手。把上级一句话整理成可执行任务。"
        "不要编造原文没有的事实；assignee 未知时用「销售专员」。"
        '输出 JSON：{"title":"≤40字标题","description":"2-4句办理说明",'
        '"assignee_label":"经办人称呼","priority":"urgent|high|normal|low",'
        '"due_hours":数字,"hints":["给上级看的短提示"]}',
        f"交办原话：{utterance.strip()}",
    )
    if not data or not str(data.get("title") or "").strip():
        return base

    priority = str(data.get("priority") or base["priority"]).lower()
    if priority not in {"urgent", "high", "normal", "low"}:
        priority = base["priority"]
    try:
        due = float(data.get("due_hours") or base["due_hours"])
    except (TypeError, ValueError):
        due = float(base["due_hours"])
    due = max(0.5, min(168.0, due))

    hints = data.get("hints") if isinstance(data.get("hints"), list) else base["hints"]
    return {
        "title": str(data.get("title") or base["title"]).strip()[:80],
        "description": str(data.get("description") or base["description"]).strip()[:1200],
        "assignee_label": str(data.get("assignee_label") or base["assignee_label"]).strip()[:40],
        "priority": priority,
        "due_hours": due,
        "hints": [str(h) for h in hints][:4],
        "mode": "llm",
    }


_STYLE_PROMPTS = {
    "concise": "改得更短更清楚，保留关键信息与承诺，去掉废话。",
    "formal": "改得更正式、礼貌，适合对客户或对外邮件，但仍简洁。",
    "followup": "保留原文主体，在末尾补一句明确的跟进动作或时间点（如「请于周五前确认」）。",
}


def _heuristic_rewrite(draft: str, style: str) -> dict[str, Any]:
    text = (draft or "").strip()
    if not text:
        return {
            "draft": "您好，关于此事我们已收到并会尽快处理，有进展会第一时间同步。谢谢。",
            "summary": "原稿为空，已给出通用回复模板",
            "bullets": ["可再改具体业务细节"],
            "mode": "heuristic",
        }

    if style == "concise":
        lines = [ln.strip() for ln in re.split(r"[\n。！？]", text) if ln.strip()]
        kept = lines[:4]
        out = "。".join(kept)
        if out and not out.endswith(("。", "！", "？")):
            out += "。"
        summary = "压缩为要点句"
    elif style == "formal":
        body = text.rstrip("。.!！")
        out = f"您好：\n\n{body}。\n\n如有疑问欢迎随时联系，谢谢。"
        summary = "套上正式称呼与收尾"
    else:
        body = text.rstrip()
        out = f"{body}\n\n请于本周内确认上述安排，我们再据此推进下一步。"
        summary = "补了一句跟进时间"

    return {
        "draft": out,
        "summary": summary,
        "bullets": [summary, "可继续手工微调后再通过"],
        "mode": "heuristic",
    }


async def rewrite_review_draft(
    draft: str,
    *,
    style: str = "concise",
    subject: str = "",
    comment: str = "",
) -> dict[str, Any]:
    style_key = style if style in _STYLE_PROMPTS else "concise"
    base = _heuristic_rewrite(draft, style_key)
    if not llm_configured():
        return base

    data = await _llm_json_or_none(
        "你是企业邮件改稿助手。根据指定风格改写回复草稿，不要编造未提供的承诺或数字。"
        '输出 JSON：{"draft":"改写后全文","summary":"一句话说明改了什么",'
        '"bullets":["给审核人看的短提示"]}',
        (
            f"风格要求：{_STYLE_PROMPTS[style_key]}\n"
            f"邮件主题：{subject or '（无）'}\n"
            f"审核备注：{comment or '（无）'}\n"
            f"原稿：\n{draft.strip()}"
        ),
    )
    if not data or not str(data.get("draft") or "").strip():
        out = dict(base)
        out["summary"] = f"{base.get('summary') or '规则改写'}（模型较慢已本地回退）"
        return out

    bullets = data.get("bullets") if isinstance(data.get("bullets"), list) else base["bullets"]
    return {
        "draft": str(data.get("draft")).strip()[:8000],
        "summary": str(data.get("summary") or base["summary"]).strip()[:200],
        "bullets": [str(b) for b in bullets][:4],
        "mode": "llm",
    }


_STAFF_KINDS = {
    "note": {
        "tag": "【附说明】",
        "sys": "你是下属向主管汇报进度的助手。根据任务写 1-2 句进度说明，语气务实，不编造未提供的结果。",
        "fallback": "进度正常，按计划推进中；有卡点会及时同步。",
    },
    "leave": {
        "tag": "【请假条】",
        "sys": "你是下属写简短请假说明的助手。结合任务写 1-2 句：请假时段 + 本事项如何衔接，不编造具体病由细节。",
        "fallback": "今日请假半天，本事项明日继续跟进，紧急可先微信联系。",
    },
    "support": {
        "tag": "【请求支援】",
        "sys": "你是下属向主管请求支援的助手。结合任务写 1-2 句：卡在哪、需要什么协助，语气清楚克制。",
        "fallback": "推进受阻，请协调资源或改期；我这边已整理当前卡点。",
    },
}


def _heuristic_staff_assist(
    kind: str, *, title: str, description: str, hint: str = ""
) -> dict[str, Any]:
    meta = _STAFF_KINDS.get(kind) or _STAFF_KINDS["note"]
    task = (title or "当前事项").strip()[:60]
    extra = (hint or "").strip()[:80]
    if kind == "note":
        body = f"关于「{task}」：{meta['fallback']}"
        if extra:
            body = f"关于「{task}」：{extra}。其余按计划推进。"
        summary = "生成进度说明"
    elif kind == "leave":
        body = f"关于「{task}」：{meta['fallback']}"
        summary = "生成请假说明"
    else:
        body = f"关于「{task}」：{meta['fallback']}"
        if "附件" in task or "合同" in task:
            body = f"关于「{task}」：材料/附件尚未齐备，请协助协调对方或延期。"
        summary = "生成支援请求"
    desc = (description or "").strip()
    if desc and kind == "note" and not extra:
        body = f"关于「{task}」：已对照交办说明推进中，完成后立即汇报。"
    text = f"{meta['tag']}{body}"
    return {
        "text": text[:480],
        "summary": summary,
        "kind": kind if kind in _STAFF_KINDS else "note",
        "mode": "heuristic",
    }


async def assist_staff_dispatch_message(
    kind: str,
    *,
    title: str = "",
    description: str = "",
    hint: str = "",
) -> dict[str, Any]:
    """下属事单：AI 生成附说明 / 请假条 / 请求支援文案。"""
    key = kind if kind in _STAFF_KINDS else "note"
    base = _heuristic_staff_assist(key, title=title, description=description, hint=hint)
    if not llm_configured():
        return base

    meta = _STAFF_KINDS[key]
    data = await _llm_json_or_none(
        meta["sys"]
        + ' 输出 JSON：{"text":"给主管看的正文（不要重复标签前缀）","summary":"一句话说明"}',
        (
            f"任务标题：{title or '（无）'}\n"
            f"交办说明：{(description or '')[:400] or '（无）'}\n"
            f"下属补充：{hint or '（无）'}\n"
            f"请直接写正文，系统会自动加上前缀 {meta['tag']}"
        ),
    )
    if not data or not str(data.get("text") or "").strip():
        out = dict(base)
        out["summary"] = f"{base.get('summary') or '规则生成'}（模型较慢已本地回退）"
        return out

    body = str(data.get("text")).strip()
    if body.startswith(("【", "[")):
        text = body[:480]
    else:
        text = f"{meta['tag']}{body}"[:480]
    return {
        "text": text,
        "summary": str(data.get("summary") or base["summary"]).strip()[:120],
        "kind": key,
        "mode": "llm",
    }
