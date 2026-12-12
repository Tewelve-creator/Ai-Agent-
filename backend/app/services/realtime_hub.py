"""WebSocket 实时推送中心：按 owner_id / 角色路由站内通知与 OA 待办变更事件。

后端以单 worker 部署（uvicorn --workers 1），连接表保存在进程内存即可，
不依赖 Redis 广播；若后续多 worker 化，只需把 publish_* 换成外部 pub/sub。
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any

from fastapi import WebSocket

from app.core.rbac import normalize_role

logger = logging.getLogger(__name__)


class RealtimeHub:
    """维护活跃 WebSocket 连接，支持按 owner_id、角色、全体三种路由方式。"""

    def __init__(self) -> None:
        self._by_owner: dict[str, set[WebSocket]] = defaultdict(set)
        self._by_role: dict[str, set[WebSocket]] = defaultdict(set)
        self._role_of: dict[WebSocket, str] = {}
        self._owner_of: dict[WebSocket, str] = {}
        self._lock = asyncio.Lock()

    # ---------- 连接生命周期 ----------
    async def register(self, websocket: WebSocket, *, owner_id: str, role: str) -> None:
        rid = normalize_role(role)
        async with self._lock:
            self._by_owner[owner_id].add(websocket)
            self._by_role[rid].add(websocket)
            self._role_of[websocket] = rid
            self._owner_of[websocket] = owner_id
            total = len(self._role_of)
        logger.info("realtime connect owner=%s role=%s total=%s", owner_id, rid, total)

    async def unregister(self, websocket: WebSocket, *, owner_id: str = "") -> None:
        async with self._lock:
            rid = self._role_of.pop(websocket, None)
            oid = self._owner_of.pop(websocket, owner_id)
            if oid:
                conns = self._by_owner.get(oid)
                if conns is not None:
                    conns.discard(websocket)
                    if not conns:
                        self._by_owner.pop(oid, None)
            if rid:
                conns = self._by_role.get(rid)
                if conns is not None:
                    conns.discard(websocket)
                    if not conns:
                        self._by_role.pop(rid, None)
            total = len(self._role_of)
        logger.info("realtime disconnect owner=%s role=%s total=%s", oid, rid, total)

    def size(self) -> int:
        return len(self._role_of)

    # ---------- 推送 ----------
    async def _send(self, targets: set[WebSocket], payload: dict[str, Any]) -> int:
        if not targets:
            return 0
        dead: list[WebSocket] = []
        sent = 0
        for ws in list(targets):
            try:
                await ws.send_json(payload)
                sent += 1
            except Exception:  # 连接已断/写失败：清理掉，避免阻塞其它推送
                dead.append(ws)
        for ws in dead:
            await self.unregister(ws)
        return sent

    async def publish_to_owner(self, owner_id: str, payload: dict[str, Any]) -> int:
        owner_id = (owner_id or "").strip()
        if not owner_id:
            return 0
        async with self._lock:
            targets = set(self._by_owner.get(owner_id, ()))
        return await self._send(targets, payload)

    async def publish_to_role(self, role: str, payload: dict[str, Any]) -> int:
        rid = normalize_role(role)
        async with self._lock:
            targets = set(self._by_role.get(rid, ()))
        return await self._send(targets, payload)

    async def publish_all(self, payload: dict[str, Any]) -> int:
        async with self._lock:
            targets = set(self._role_of)
        return await self._send(targets, payload)

    async def publish_notification(
        self,
        payload: dict[str, Any],
        *,
        owner_id: str = "",
        role: str = "*",
    ) -> int:
        """按通知的接收目标路由：精确 owner 优先，其次按角色，最后全员。"""
        owner_id = (owner_id or "").strip()
        rid = (role or "*").strip() or "*"
        if owner_id:
            return await self.publish_to_owner(owner_id, payload)
        if rid != "*":
            return await self.publish_to_role(rid, payload)
        return await self.publish_all(payload)


hub = RealtimeHub()


async def publish_safely(coro) -> None:
    """推送失败（连接已断等）不得影响主业务流程。"""
    try:
        await coro
    except Exception:  # pragma: no cover - 纯防御
        logger.warning("realtime publish failed", exc_info=True)
