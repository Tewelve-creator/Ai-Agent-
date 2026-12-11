"""速率限制：优先 Redis（跨进程），不可用时回退进程内滑动窗口。"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException

_lock = Lock()
_buckets: dict[str, deque[float]] = defaultdict(deque)
_inflight: dict[str, int] = defaultdict(int)

# owner_id + route -> (max_calls, window_seconds)
LIMITS: dict[str, tuple[int, int]] = {
    "auth:send-code:ip": (6, 60),
    "auth:send-code:phone": (5, 3600),
    "auth:send-code:global": (100, 3600),
    "auth:ticket": (20, 60),
    "auth:refresh": (30, 60),
    "auth:session": (30, 60),
    "auth:demo-session": (20, 60),
    "assistant:chat": (30, 60),
    "assistant:upload": (10, 60),
    "assistant:docx": (10, 60),
    "assistant:stt": (8, 60),
    "assistant:image_gen": (5, 60),
    # 方案 A 多图分别出图：更严，防单次 3× 账单放大
    "assistant:image_gen_split": (2, 60),
    "ppt:outline": (10, 60),
    "ppt:notes": (20, 60),
    "ppt:generate": (10, 60),
    "excel:upload": (20, 60),
    "excel:generate": (10, 60),
    "excel:agent": (30, 60),
    "excel:inspect": (20, 60),
    "ppt:illustrate": (8, 60),
    "attendance:enroll": (5, 60),
    "attendance:punch": (12, 60),
    "attendance:query": (60, 60),
    "attendance:shift_default": (10, 60),
    "attendance:admin": (20, 60),
    "attendance:export": (6, 60),
    "attendance:appeal": (10, 60),
}

# 同 owner 同时进行中的请求上限（防并发打爆 LLM / 生图额度）
INFLIGHT_LIMITS: dict[str, int] = {
    "assistant:stt": 1,
    "assistant:image_gen": 2,
    "assistant:upload": 2,
    "attendance:enroll": 1,
    "attendance:punch": 2,
    "attendance:shift_default": 1,
    "attendance:makeup": 1,
    "attendance:appeal": 1,
}


def _redis():
    try:
        from app.services.cache_helper import _get_redis

        return _get_redis()
    except Exception:  # noqa: BLE001
        return None


def _check_rate_limit_redis(key: str, max_calls: int, window: int, n: int) -> bool:
    """滑动窗口：True=已记录放行；False=应回退内存。超限直接抛 429。"""
    client = _redis()
    if not client:
        return False
    now = time.time()
    redis_key = f"rl:v1:{key}"
    try:
        pipe = client.pipeline()
        pipe.zremrangebyscore(redis_key, 0, now - window)
        pipe.zcard(redis_key)
        results = pipe.execute()
        current = int(results[1] or 0)
        if current + n > max_calls:
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")
        pipe = client.pipeline()
        for _ in range(n):
            member = f"{now:.6f}:{uuid.uuid4().hex[:8]}"
            pipe.zadd(redis_key, {member: now})
        pipe.expire(redis_key, window + 1)
        pipe.execute()
        return True
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        return False


def _check_rate_limit_memory(key: str, max_calls: int, window: int, n: int) -> None:
    now = time.monotonic()
    with _lock:
        bucket = _buckets[key]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) + n > max_calls:
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")
        for _ in range(n):
            bucket.append(now)


def check_rate_limit(owner_id: str, route_key: str, *, cost: int = 1) -> None:
    """滑动窗口限流。cost 表示本次占用次数（多图分别出图按张计）。"""
    limit = LIMITS.get(route_key)
    if not limit:
        return
    max_calls, window = limit
    n = max(1, int(cost or 1))
    key = f"{owner_id}:{route_key}"
    if _check_rate_limit_redis(key, max_calls, window, n):
        return
    _check_rate_limit_memory(key, max_calls, window, n)


def _inflight_max(route_key: str) -> int | None:
    if route_key in INFLIGHT_LIMITS:
        return INFLIGHT_LIMITS[route_key]
    if route_key.startswith("attendance:makeup_review:"):
        return 1
    return None


def acquire_inflight(owner_id: str, route_key: str) -> None:
    max_n = _inflight_max(route_key)
    if not max_n:
        return
    key = f"{owner_id}:{route_key}"
    client = _redis()
    if client is not None:
        redis_key = f"inflight:v1:{key}"
        try:
            n = int(client.incr(redis_key))
            if n == 1:
                client.expire(redis_key, 120)
            if n > max_n:
                client.decr(redis_key)
                raise HTTPException(status_code=429, detail="已有同类任务进行中，请稍后再试")
            return
        except HTTPException:
            raise
        except Exception:  # noqa: BLE001
            pass
    with _lock:
        if _inflight[key] >= max_n:
            raise HTTPException(status_code=429, detail="已有同类任务进行中，请稍后再试")
        _inflight[key] += 1


def release_inflight(owner_id: str, route_key: str) -> None:
    if _inflight_max(route_key) is None:
        return
    key = f"{owner_id}:{route_key}"
    client = _redis()
    if client is not None:
        redis_key = f"inflight:v1:{key}"
        try:
            n = int(client.decr(redis_key))
            if n <= 0:
                client.delete(redis_key)
            return
        except Exception:  # noqa: BLE001
            pass
    with _lock:
        _inflight[key] = max(0, _inflight[key] - 1)
        if _inflight[key] == 0:
            _inflight.pop(key, None)
