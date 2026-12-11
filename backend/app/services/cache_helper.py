"""Redis 缓存辅助（可选；不可用时静默降级）。"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

_redis_client: Any = None
_redis_checked = False


def _get_redis():
    global _redis_client, _redis_checked
    if _redis_checked:
        return _redis_client
    _redis_checked = True
    url = (settings.redis_url or "").strip()
    if not url:
        return None
    try:
        import redis

        client = redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        client.ping()
        _redis_client = client
    except Exception as exc:  # noqa: BLE001
        logger.debug("Redis 不可用，跳过缓存: %s", exc)
        _redis_client = None
    return _redis_client


def cache_get(key: str) -> Any | None:
    client = _get_redis()
    if not client:
        return None
    try:
        raw = client.get(key)
        if raw is None:
            return None
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return None


def cache_set(key: str, value: Any, ttl_seconds: int = 3600) -> None:
    client = _get_redis()
    if not client:
        return
    try:
        client.setex(key, ttl_seconds, json.dumps(value, ensure_ascii=False))
    except Exception:  # noqa: BLE001
        return
