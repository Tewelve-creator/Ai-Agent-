"""工作流域 → RAG 模块 API。"""

from __future__ import annotations

from typing import Any

from app.agents.orchestrator.http_client import ModuleApiError, api_prefix, request_json

# 画布 kb_scope → 匹配知识库 name/category 的关键词
_SCOPE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "default": ("默认", "default", "通用", "未分类"),
    "faq": ("faq", "FAQ", "问答", "常见问题"),
    "policy": ("制度", "规范", "政策", "policy", "规章"),
    "pricing": ("产品", "报价", "pricing", "price", "价目", "席位"),
}


def list_knowledge_bases(owner_id: str | None = None) -> list[dict[str, Any]]:
    payload = request_json("GET", f"{api_prefix()}/rag/knowledge-bases", owner_id=owner_id)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    items = data.get("items") if isinstance(data, dict) else None
    return list(items) if isinstance(items, list) else []


def resolve_knowledge_base_id(
    kb_scope: str,
    *,
    explicit_id: str | None = None,
    owner_id: str | None = None,
) -> str | None:
    """将节点配置的知识库范围解析为 knowledge_base_id。"""
    if explicit_id and str(explicit_id).strip():
        return str(explicit_id).strip()

    try:
        items = list_knowledge_bases(owner_id=owner_id)
    except ModuleApiError:
        return None
    if not items:
        return None

    scope = (kb_scope or "default").strip().lower()
    keywords = _SCOPE_KEYWORDS.get(scope, _SCOPE_KEYWORDS["default"])

    for kb in items:
        blob = f"{kb.get('name') or ''} {kb.get('category') or ''}"
        if any(k.lower() in blob.lower() for k in keywords):
            kid = kb.get("id")
            if kid:
                return str(kid)

    # default / 未命中：取第一个知识库
    first = items[0].get("id")
    return str(first) if first else None


def search(
    *,
    question: str,
    knowledge_base_id: str | None = None,
    knowledge_base_ids: list[str] | None = None,
    top_k: int = 5,
    search_mode: str = "hybrid",
    score_threshold: float | None = None,
    owner_id: str | None = None,
) -> dict[str, Any]:
    """调用 POST /rag/search，并按相似度阈值过滤。"""
    fetch_k = max(int(top_k), 1)
    if score_threshold is not None:
        # 先多取一些再过滤，避免阈值过滤后过少
        fetch_k = max(fetch_k * 3, fetch_k)

    payload = request_json(
        "POST",
        f"{api_prefix()}/rag/search",
        owner_id=owner_id,
        json_body={
            "question": question,
            "knowledge_base_id": knowledge_base_id,
            "knowledge_base_ids": knowledge_base_ids,
            "top_k": fetch_k,
            "search_mode": search_mode,
        },
    )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ModuleApiError("RAG 检索返回格式异常")

    items = data.get("items") if isinstance(data.get("items"), list) else []
    threshold = float(score_threshold) if score_threshold is not None else None
    filtered: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            score = float(item.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        if threshold is not None and score < threshold:
            continue
        filtered.append(item)
        if len(filtered) >= max(int(top_k), 1):
            break

    return {
        **data,
        "items": filtered,
        "hit_count": len(filtered),
        "score_threshold": threshold,
        "raw_hit_count": len(items),
        "knowledge_base_id": knowledge_base_id or data.get("knowledge_base_id"),
    }
