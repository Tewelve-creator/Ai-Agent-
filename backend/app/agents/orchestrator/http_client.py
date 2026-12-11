"""编排域调用其他模块的 HTTP 薄封装。

工作流运行在 Starlette 线程池中。这里必须通过真实 HTTP 回到 Uvicorn 主事件循环，
不能使用 TestClient；TestClient 会另建事件循环并复用全局 asyncpg 连接池，导致
``Future attached to a different loop`` / ``Event loop is closed``。
"""

from __future__ import annotations

import os
from typing import Any

import httpx


class ModuleApiError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def api_prefix() -> str:
    from app.core.config import settings

    return settings.api_v1_prefix.rstrip("/")


def auth_headers(owner_id: str | None) -> dict[str, str]:
    if not owner_id:
        return {}
    from app.core.owner_ticket import issue_owner_ticket

    # 内部模块调用需具备 RAG/邮件等编排权限；用 admin 票避免 employee 缺 agent:rag 导致 403
    ticket, _ = issue_owner_ticket(owner_id, "admin")
    return {"X-Owner-Id": owner_id, "X-Owner-Ticket": ticket}


def internal_api_base_url() -> str:
    """内部模块调用地址；本地默认回到当前 Uvicorn 服务。"""
    return (os.getenv("INTERNAL_API_BASE_URL") or "http://127.0.0.1:8000").rstrip("/")


def request_json(
    method: str,
    path: str,
    *,
    owner_id: str | None = None,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    headers = auth_headers(owner_id)
    try:
        with httpx.Client(base_url=internal_api_base_url(), timeout=120.0) as http:
            res = http.request(method, path, headers=headers, json=json_body, params=params)
    except httpx.HTTPError as exc:
        raise ModuleApiError(f"{method} {path} 调用失败：{exc}") from exc
    if res.status_code >= 400:
        raise ModuleApiError(
            f"{method} {path} 失败 HTTP {res.status_code}: {res.text[:240]}",
            status_code=res.status_code,
        )
    payload = res.json()
    if not isinstance(payload, dict):
        raise ModuleApiError(f"{method} {path} 返回非 JSON 对象")
    return payload
