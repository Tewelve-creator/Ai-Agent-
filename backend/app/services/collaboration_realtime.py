"""进程内协作文档实时通道。

文档内容由浏览器端 Yjs（CRDT）合并；这里不解析更新，只负责把二进制更新
转发给同一文档房间的其他成员，并维护短暂的状态快照和在线成员。
"""
from __future__ import annotations

import asyncio
import base64
import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import WebSocket
from app.services.cache_helper import cache_get, cache_set

logger = logging.getLogger(__name__)
_STATE_TTL_SECONDS = 24 * 60 * 60


@dataclass
class Peer:
    id: str
    owner_id: str
    name: str
    ws: WebSocket


@dataclass
class Room:
    peers: dict[str, Peer] = field(default_factory=dict)
    # 新加入者重放这份 CRDT 全量状态，再接收后续增量。
    snapshot: bytes | None = None
    pending_state_peer: str = ""
    bootstrap_reserved: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_rooms: dict[str, Room] = {}
_rooms_lock = asyncio.Lock()


async def _room(key: str) -> Room:
    async with _rooms_lock:
        return _rooms.setdefault(key, Room())


def _members(room: Room) -> list[dict[str, str]]:
    return [{"id": peer.id, "name": peer.name} for peer in room.peers.values()]


async def join(key: str, owner_id: str, name: str, ws: WebSocket) -> tuple[str, list[dict[str, str]], bytes | None, bool]:
    room = await _room(key)
    peer_id = uuid4().hex
    # 内存房间可能因重启或所有成员离开被回收。Redis 可用时恢复最后一次
    # 完整 Yjs 状态；Redis 异常时自然降级为数据库正文 bootstrap。
    if room.snapshot is None:
        cached = cache_get(f"collab:state:{key}")
        encoded = cached.get("update") if isinstance(cached, dict) else None
        if isinstance(encoded, str):
            try:
                room.snapshot = base64.b64decode(encoded.encode("ascii"), validate=True)
            except Exception:  # noqa: BLE001
                logger.warning("协作状态缓存格式无效，改用数据库正文: %s", key)
    async with room.lock:
        # 第一个连接以数据库正文初始化 Yjs；后续连接只重放 CRDT 状态，避免重复插入正文。
        bootstrap = room.snapshot is None and not room.bootstrap_reserved
        if bootstrap:
            room.bootstrap_reserved = True
        existing = _members(room)
        room.peers[peer_id] = Peer(peer_id, owner_id, name, ws)
        snapshot = room.snapshot
    return peer_id, existing, snapshot, bootstrap


async def leave(key: str, peer_id: str) -> None:
    room = _rooms.get(key)
    if not room:
        return
    async with room.lock:
        room.peers.pop(peer_id, None)
        peers = list(room.peers.values())
        empty = not room.peers
    await _broadcast_json(peers, {"type": "presence", "action": "leave", "peer_id": peer_id})
    # 所有人离开后以已持久化的数据库正文作为下一次打开的基线。进程内旧快照
    # 可能缺少最后几次增量，继续保留会造成重新打开后内容回退。
    if empty:
        async with _rooms_lock:
            if _rooms.get(key) is room and not room.peers:
                _rooms.pop(key, None)
        return


async def publish_presence(key: str, peer_id: str, action: str, cell: str = "") -> None:
    room = _rooms.get(key)
    if not room:
        return
    async with room.lock:
        peer = room.peers.get(peer_id)
        # 当前客户端已有自己的编辑状态，不应再把自己作为“其他协作者”显示。
        peers = [item for item in room.peers.values() if item.id != peer_id]
    if peer:
        await _broadcast_json(peers, {"type": "presence", "action": action, "peer_id": peer.id, "name": peer.name, "cell": cell})


async def begin_snapshot(key: str, peer_id: str) -> None:
    room = _rooms.get(key)
    if not room:
        return
    async with room.lock:
        if peer_id in room.peers:
            room.pending_state_peer = peer_id


async def request_snapshot(key: str, joining_peer_id: str) -> None:
    """要求已在线的成员发出当前完整 CRDT 状态，避免新成员只拿到旧快照。"""
    room = _rooms.get(key)
    if not room:
        return
    async with room.lock:
        peers = [peer for peer_id, peer in room.peers.items() if peer_id != joining_peer_id]
    await _broadcast_json(peers, {"type": "sync-request"})


async def publish_binary(key: str, peer_id: str, update: bytes) -> None:
    room = _rooms.get(key)
    if not room or not update:
        return
    async with room.lock:
        if room.pending_state_peer == peer_id:
            room.snapshot = update
            room.pending_state_peer = ""
            try:
                cache_set(f"collab:state:{key}", {"update": base64.b64encode(update).decode("ascii")}, _STATE_TTL_SECONDS)
            except Exception:  # noqa: BLE001
                logger.warning("协作状态写入 Redis 失败，已降级为进程内同步: %s", key)
        peers = [peer for pid, peer in room.peers.items() if pid != peer_id]
    for peer in peers:
        try:
            await peer.ws.send_bytes(update)
        except Exception:
            pass


async def _broadcast_json(peers: list[Peer], payload: dict) -> None:
    for peer in peers:
        try:
            await peer.ws.send_json(payload)
        except Exception:
            pass
