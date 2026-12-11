"""轻量 GraphRAG：实体抽取 + 检索时图增强加分（周生栋）。"""
from __future__ import annotations

import re

# 常见虚词，避免噪声实体
_STOP = frozenset(
    "的 了 在 是 我 有 和 就 不 人 都 一 一个 上 也 很 到 说 要 去 你 会 着 没有 看 好 自己 这".split()
)


def extract_entities(text: str, *, max_entities: int = 16) -> list[str]:
    """从文本抽取候选实体（规则法，无额外模型依赖）。"""
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        w = re.sub(r"\s+", "", raw).strip("，。；：、")
        if len(w) < 2 or w in _STOP or w in seen:
            return
        seen.add(w)
        found.append(w[:40])

    for m in re.finditer(r"[「『\"']([^」』\"']{2,24})[」』\"']", text):
        _add(m.group(1))
    for m in re.finditer(r"[\u4e00-\u9fff]{2,8}", text):
        _add(m.group())
    for m in re.finditer(r"\b[A-Z][A-Za-z0-9_-]{2,}\b", text):
        _add(m.group())

    return found[:max_entities]


def entity_overlap_score(question: str, chunk_entities: list[str] | None) -> float:
    """问题实体与 chunk 实体重叠比例 0~1。"""
    q_ents = set(extract_entities(question, max_entities=12))
    if not q_ents:
        return 0.0
    c_ents = set(chunk_entities or [])
    if not c_ents:
        return 0.0
    return len(q_ents & c_ents) / len(q_ents)
