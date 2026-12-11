"""统一 LLM 客户端：有密钥时走 OpenAI 兼容接口，否则返回 None 由各 Agent 走规则回退。"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

_last_error: str | None = None

# 火山方舟标准 API 的模型 ID；别名避免配置写成展示名直接 404
_MODEL_ALIASES = {
    "glm-5.2": "glm-5-2-260617",
    "glm-5-2": "glm-5-2-260617",
    "glm-4.5-air": "glm-4-5-air-20250728",
    # 豆包 Seed 多模态（听写 / input_audio）
    "doubao-seed-2.0-lite": "doubao-seed-2-0-lite-260428",
    "Doubao-Seed-2.0-lite": "doubao-seed-2-0-lite-260428",
    "doubao-seed-2-0-lite": "doubao-seed-2-0-lite-260428",
    # 豆包 Seed 2.1（助手 / PPT / 理解示例图）
    "Doubao-Seed-2.1-turbo": "doubao-seed-2-1-turbo-260628",
    "doubao-seed-2.1-turbo": "doubao-seed-2-1-turbo-260628",
    "doubao-seed-2-1-turbo": "doubao-seed-2-1-turbo-260628",
    "Doubao-Seed-2.1-pro": "doubao-seed-2-1-pro-260628",
    "doubao-seed-2.1-pro": "doubao-seed-2-1-pro-260628",
    # 即梦 Seedream 文生图 / 图生图
    "Doubao-Seedream-5-0-lite": "doubao-seedream-5-0-260128",
    "Doubao-Seedream-5.0-lite": "doubao-seedream-5-0-260128",
    "doubao-seedream-5-0-lite": "doubao-seedream-5-0-260128",
    "doubao-seedream-5.0-lite": "doubao-seedream-5-0-260128",
    "seedream-5-0-lite": "doubao-seedream-5-0-260128",
    "seedream-5.0-lite": "doubao-seedream-5-0-260128",
}

_CODING_PLAN_BASE = "https://ark.cn-beijing.volces.com/api/coding/v3"
_ARK_CHAT_BASE = "https://ark.cn-beijing.volces.com/api/v3"


def _is_placeholder_llm(value: str) -> bool:
    raw = (value or "").strip().lower()
    if not raw:
        return True
    markers = (
        "change_me",
        "xxxxxxxx",
        "sk-dev-placeholder",
        "your_",
        "placeholder",
    )
    return any(m in raw for m in markers)


def llm_configured() -> bool:
    return bool(
        settings.llm_api_key
        and settings.llm_model
        and not _is_placeholder_llm(settings.llm_api_key)
        and not _is_placeholder_llm(settings.llm_model)
    )


def _resolved_model() -> str:
    name = (settings.llm_model or "").strip()
    return _MODEL_ALIASES.get(name, name)


def _resolved_base_url() -> str:
    url = (settings.llm_base_url or "").rstrip("/")
    # Coding Plan 仅给编程工具额度；本系统走标准 Chat API
    if url.rstrip("/") == _CODING_PLAN_BASE.rstrip("/") or url.endswith("/api/coding/v3"):
        return _ARK_CHAT_BASE
    return url or _ARK_CHAT_BASE


def last_llm_error() -> str | None:
    """最近一次 LLM 调用失败原因（供前端提示）。"""
    return _last_error


def get_chat_model(*, timeout: float = 60):
    """返回 LangChain ChatModel；未配置时返回 None。"""
    global _last_error
    if not llm_configured():
        _last_error = "未配置 LLM_API_KEY 或 LLM_MODEL"
        return None
    try:
        from langchain_openai import ChatOpenAI

        kwargs: dict[str, Any] = {
            "model": _resolved_model(),
            "api_key": settings.llm_api_key,
            "temperature": 0.2,
            "timeout": max(5.0, float(timeout)),
        }
        base_url = _resolved_base_url()
        if base_url:
            kwargs["base_url"] = base_url
        return ChatOpenAI(**kwargs)
    except Exception as exc:  # noqa: BLE001
        _last_error = f"LLM 初始化失败: {exc}"
        logger.warning("LLM init failed: %s", exc)
        return None


def complete_json(system: str, user: str) -> dict[str, Any] | None:
    """同步调用 LLM 并解析 JSON；失败返回 None。"""
    global _last_error
    _last_error = None
    model = get_chat_model()
    if model is None:
        if not _last_error:
            _last_error = "LLM 未就绪"
        return None
    try:
        from langchain_core.messages import HumanMessage, SystemMessage

        resp = model.invoke(
            [
                SystemMessage(content=system + "\n只输出合法 JSON 对象，不要 Markdown。"),
                HumanMessage(content=user),
            ]
        )
        text = getattr(resp, "content", None) or str(resp)
        data = _parse_json_object(text)
        if data is None:
            _last_error = "模型返回内容无法解析为 JSON"
        return data
    except Exception as exc:  # noqa: BLE001
        _last_error = str(exc)[:400]
        logger.warning("LLM call failed: %s", exc)
        return None


async def acomplete_json(
    system: str, user: str, *, timeout: float | None = None
) -> dict[str, Any] | None:
    """调用 LLM 并解析 JSON 对象；失败返回 None。"""
    global _last_error
    _last_error = None
    model = get_chat_model(timeout=float(timeout) if timeout is not None else 60)
    if model is None:
        if not _last_error:
            _last_error = "LLM 未就绪"
        return None
    try:
        from langchain_core.messages import HumanMessage, SystemMessage

        coro = model.ainvoke(
            [
                SystemMessage(content=system + "\n只输出合法 JSON 对象，不要 Markdown。"),
                HumanMessage(content=user),
            ]
        )
        if timeout is not None:
            resp = await asyncio.wait_for(coro, timeout=float(timeout) + 1.0)
        else:
            resp = await coro
        text = getattr(resp, "content", None) or str(resp)
        data = _parse_json_object(text)
        if data is None:
            _last_error = "模型返回内容无法解析为 JSON"
        return data
    except asyncio.TimeoutError:
        _last_error = "LLM 调用超时"
        logger.warning("LLM call timed out after %ss", timeout)
        return None
    except Exception as exc:  # noqa: BLE001
        _last_error = str(exc)[:400]
        logger.warning("LLM call failed: %s", exc)
        return None


def _parse_json_object(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
    if fence:
        raw = fence.group(1).strip()
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            try:
                data = json.loads(raw[start : end + 1])
                return data if isinstance(data, dict) else None
            except json.JSONDecodeError:
                return None
        return None
