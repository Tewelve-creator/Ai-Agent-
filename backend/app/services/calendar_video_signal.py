"""日程视频会议 WebRTC 信令（进程内房间）。

公共 Jitsi 禁止第三方 iframe，因此改用本站 WebRTC + WebSocket 信令，会议在页面弹层内打开。
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from dataclasses import dataclass, field

from fastapi import WebSocket

logger = logging.getLogger("app.calendar_video_signal")

_ROOM_RE = re.compile(r"^[A-Za-z0-9_-]{4,128}$")
_PEER_RE = re.compile(r"^[a-f0-9]{8,32}$")
_ALLOWED_REACTIONS = frozenset({"👍", "👏", "❤️", "❤", "😂", "🎉", "👋", "🔥", "✅"})
# 主持人信令闪断（切桌面 / 共享屏后台节流）宽限，到期仍未重连才散会
_HOST_RECONNECT_GRACE_SEC = 25.0


@dataclass
class _Peer:
    peer_id: str
    owner_id: str
    display_name: str
    ws: WebSocket
    cam_on: bool = True
    mic_on: bool = True
    sharing: bool = False


@dataclass
class _Room:
    name: str
    peers: dict[str, _Peer] = field(default_factory=dict)
    host_peer_id: str = ""
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending_host_peer_id: str = ""
    pending_host_owner_id: str = ""
    pending_host_display_name: str = ""
    host_grace_task: asyncio.Task | None = None


_ROOMS: dict[str, _Room] = {}
_ROOMS_LOCK = asyncio.Lock()


async def start_signal_runtime() -> None:
    """进程内信令无需额外运行时；保留钩子供应用 lifespan 调用。"""
    logger.info("calendar video signal runtime ready (in-process)")


async def stop_signal_runtime() -> None:
    """关闭所有房间连接（应用退出时）。"""
    async with _ROOMS_LOCK:
        rooms = list(_ROOMS.values())
        _ROOMS.clear()
    for room in rooms:
        _cancel_host_grace(room)
        for peer in list(room.peers.values()):
            try:
                await peer.ws.close()
            except Exception:  # noqa: BLE001
                pass
        room.peers.clear()
    logger.info("calendar video signal runtime stopped")


def valid_room_name(name: str) -> bool:
    return bool(_ROOM_RE.match((name or "").strip()))


def valid_peer_id(peer_id: str) -> bool:
    return bool(_PEER_RE.match((peer_id or "").strip()))


def valid_reaction(emoji: str) -> bool:
    raw = (emoji or "").strip()
    return raw in _ALLOWED_REACTIONS or raw.replace("\ufe0f", "") in _ALLOWED_REACTIONS


def new_peer_id() -> str:
    return secrets.token_hex(8)


async def _get_room(name: str) -> _Room:
    async with _ROOMS_LOCK:
        room = _ROOMS.get(name)
        if not room:
            room = _Room(name=name)
            _ROOMS[name] = room
        return room


async def _drop_room_if_empty(name: str) -> None:
    async with _ROOMS_LOCK:
        room = _ROOMS.get(name)
        if room and not room.peers and not room.pending_host_peer_id:
            _ROOMS.pop(name, None)


def _peer_public(p: _Peer, host_peer_id: str) -> dict:
    return {
        "peer_id": p.peer_id,
        "display_name": p.display_name,
        "owner_id": p.owner_id,
        "is_host": p.peer_id == host_peer_id,
        "cam_on": p.cam_on,
        "mic_on": p.mic_on,
        "sharing": p.sharing,
    }


def _cancel_host_grace(room: _Room) -> None:
    task = room.host_grace_task
    room.host_grace_task = None
    if task and not task.done():
        task.cancel()


async def _finalize_host_timeout(room_name: str, peer_id: str) -> None:
    try:
        await asyncio.sleep(_HOST_RECONNECT_GRACE_SEC)
    except asyncio.CancelledError:
        return
    room = await _get_room(room_name)
    targets: list[_Peer] = []
    async with room.lock:
        if room.pending_host_peer_id != peer_id:
            return
        room.pending_host_peer_id = ""
        room.pending_host_owner_id = ""
        room.pending_host_display_name = ""
        room.host_grace_task = None
        room.host_peer_id = ""
        targets = list(room.peers.values())
        room.peers.clear()
    await _drop_room_if_empty(room_name)
    if not targets:
        return
    await _broadcast(
        targets,
        {"type": "meeting-ended", "reason": "host_left", "peer_id": peer_id},
    )
    for peer in targets:
        try:
            await peer.ws.close(code=4000)
        except Exception:
            pass


async def join_room(
    *,
    room_name: str,
    peer_id: str,
    owner_id: str,
    display_name: str,
    ws: WebSocket,
) -> tuple[str, list[dict], str, bool, bool]:
    """返回 (resolved_peer_id, 已有 peers, host_peer_id, 是否主持人, 是否重连回收)。"""
    room = await _get_room(room_name)
    name = display_name or "用户"
    stale_ws: WebSocket | None = None
    async with room.lock:
        resolved = peer_id
        reclaimed = False

        existing = room.peers.get(resolved)
        if existing and existing.owner_id == owner_id:
            stale_ws = existing.ws
            existing.ws = ws
            existing.display_name = name
            reclaimed = True
        elif (
            room.pending_host_peer_id
            and room.pending_host_peer_id == resolved
            and room.pending_host_owner_id == owner_id
        ):
            _cancel_host_grace(room)
            room.pending_host_peer_id = ""
            room.pending_host_owner_id = ""
            room.pending_host_display_name = ""
            room.host_peer_id = resolved
            room.peers[resolved] = _Peer(
                peer_id=resolved,
                owner_id=owner_id,
                display_name=name,
                ws=ws,
            )
            reclaimed = True
        else:
            if not valid_peer_id(resolved) or resolved in room.peers:
                resolved = new_peer_id()
            room.peers[resolved] = _Peer(
                peer_id=resolved,
                owner_id=owner_id,
                display_name=name,
                ws=ws,
            )
            if not room.host_peer_id and not room.pending_host_peer_id:
                room.host_peer_id = resolved

        host_peer_id = room.host_peer_id
        is_host = host_peer_id == resolved
        others = [
            _peer_public(p, host_peer_id)
            for pid, p in room.peers.items()
            if pid != resolved
        ]

    if stale_ws is not None and stale_ws is not ws:
        try:
            await stale_ws.close(code=4001)
        except Exception:
            pass

    return resolved, others, host_peer_id, is_host, reclaimed


async def leave_room(
    room_name: str,
    peer_id: str,
    *,
    ws: WebSocket | None = None,
) -> None:
    room = await _get_room(room_name)
    was_host = False
    transfer_host_id = ""
    targets: list[_Peer] = []
    start_grace = False
    grace_peer = ""

    async with room.lock:
        peer = room.peers.get(peer_id)
        if peer is not None and ws is not None and peer.ws is not ws:
            # 已被新连接回收，忽略旧 socket 的 leave
            return
        if not peer and room.pending_host_peer_id != peer_id:
            return
        was_host = room.host_peer_id == peer_id
        if peer is not None:
            room.peers.pop(peer_id, None)

        if was_host:
            others = list(room.peers.values())
            if others:
                transfer_host_id = others[0].peer_id
                room.host_peer_id = transfer_host_id
                targets = others
            else:
                room.pending_host_peer_id = peer_id
                room.pending_host_owner_id = peer.owner_id if peer else room.pending_host_owner_id
                room.pending_host_display_name = (
                    peer.display_name if peer else room.pending_host_display_name
                )
                room.host_peer_id = peer_id
                start_grace = True
                grace_peer = peer_id
                _cancel_host_grace(room)
                room.host_grace_task = asyncio.create_task(
                    _finalize_host_timeout(room_name, peer_id)
                )
        else:
            targets = list(room.peers.values())

    await _drop_room_if_empty(room_name)

    if was_host and transfer_host_id:
        await _broadcast(targets, {"type": "peer-left", "peer_id": peer_id})
        await _broadcast(
            targets,
            {"type": "host-changed", "host_peer_id": transfer_host_id},
        )
        return

    if start_grace:
        logger.info(
            "host disconnected, grace %.0fs room=%s peer=%s",
            _HOST_RECONNECT_GRACE_SEC,
            room_name,
            grace_peer,
        )
        return

    if targets:
        await _broadcast(targets, {"type": "peer-left", "peer_id": peer_id})


async def end_meeting(room_name: str, from_peer: str) -> None:
    """主持人主动结束：广播后强制断开其余人并移出房间。"""
    room = await _get_room(room_name)
    async with room.lock:
        if room.host_peer_id != from_peer and room.pending_host_peer_id != from_peer:
            return
        _cancel_host_grace(room)
        room.pending_host_peer_id = ""
        room.pending_host_owner_id = ""
        room.pending_host_display_name = ""
        targets = [p for pid, p in room.peers.items() if pid != from_peer]
        for pid in list(room.peers):
            if pid != from_peer:
                room.peers.pop(pid, None)
        room.host_peer_id = from_peer
    await _broadcast(
        targets,
        {"type": "meeting-ended", "reason": "host_ended", "peer_id": from_peer},
    )
    for peer in targets:
        try:
            await peer.ws.close(code=4000)
        except Exception:
            pass
    await _drop_room_if_empty(room_name)


async def transfer_host(room_name: str, from_peer: str, to_peer: str) -> bool:
    """主持人主动将会控权转交给指定参会者。"""
    room = await _get_room(room_name)
    async with room.lock:
        if room.host_peer_id != from_peer:
            return False
        if to_peer == from_peer or to_peer not in room.peers:
            return False
        room.host_peer_id = to_peer
        targets = list(room.peers.values())
    await _broadcast(
        targets,
        {
            "type": "host-changed",
            "host_peer_id": to_peer,
            "from": from_peer,
            "reason": "transfer",
        },
    )
    return True


async def announce_join(room_name: str, peer_id: str, display_name: str, owner_id: str) -> None:
    room = await _get_room(room_name)
    async with room.lock:
        peer = room.peers.get(peer_id)
        is_host = room.host_peer_id == peer_id
        targets = [p for pid, p in room.peers.items() if pid != peer_id]
        cam_on = peer.cam_on if peer else True
        mic_on = peer.mic_on if peer else True
        sharing = peer.sharing if peer else False
    await _broadcast(
        targets,
        {
            "type": "peer-joined",
            "peer_id": peer_id,
            "display_name": display_name,
            "owner_id": owner_id,
            "is_host": is_host,
            "cam_on": cam_on,
            "mic_on": mic_on,
            "sharing": sharing,
        },
    )


async def set_media_state(
    room_name: str,
    peer_id: str,
    *,
    cam_on: bool | None = None,
    mic_on: bool | None = None,
    sharing: bool | None = None,
    control: bool = False,
) -> None:
    """更新并广播媒体状态。

    ``control`` 仅作为本次广播的瞬时标记：True 表示这是用户主动开关摄像头，
    接收端需联动本机设备；跟随动作/状态告知为 False，避免多端来回回弹。
    """
    room = await _get_room(room_name)
    async with room.lock:
        peer = room.peers.get(peer_id)
        if not peer:
            return
        if cam_on is not None:
            peer.cam_on = bool(cam_on)
        if mic_on is not None:
            peer.mic_on = bool(mic_on)
        if sharing is not None:
            peer.sharing = bool(sharing)
        payload = {
            "type": "media-state",
            "from": peer_id,
            "cam_on": peer.cam_on,
            "mic_on": peer.mic_on,
            "sharing": peer.sharing,
            "control": bool(control),
        }
        targets = [p for pid, p in room.peers.items() if pid != peer_id]
    await _broadcast(targets, payload)


async def relay(room_name: str, from_peer: str, message: dict) -> None:
    to_peer = str(message.get("to") or "")
    if not to_peer:
        return
    room = await _get_room(room_name)
    async with room.lock:
        target = room.peers.get(to_peer)
    if not target:
        return
    payload = {**message, "from": from_peer}
    try:
        await target.ws.send_json(payload)
    except Exception:  # noqa: BLE001
        logger.debug("relay failed room=%s to=%s", room_name, to_peer)


async def broadcast_reaction(
    room_name: str,
    *,
    from_peer: str,
    display_name: str,
    emoji: str,
) -> None:
    if not valid_reaction(emoji):
        return
    room = await _get_room(room_name)
    async with room.lock:
        targets = list(room.peers.values())
    await _broadcast(
        targets,
        {
            "type": "reaction",
            "from": from_peer,
            "display_name": display_name,
            "emoji": emoji.strip(),
        },
    )


_CHAT_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def normalize_chat_text(raw: str, *, max_len: int = 500) -> str:
    text = _CHAT_CTRL_RE.sub("", (raw or "").replace("\r\n", "\n").replace("\r", "\n")).strip()
    if len(text) > max_len:
        text = text[:max_len]
    return text


async def broadcast_chat(
    room_name: str,
    *,
    from_peer: str,
    display_name: str,
    text: str,
    role_label: str = "",
    to_peer: str = "",
) -> None:
    body = normalize_chat_text(text)
    if not body:
        return
    role = (role_label or "").strip()[:8]
    target_id = (to_peer or "").strip()
    room = await _get_room(room_name)
    async with room.lock:
        if target_id:
            # 私聊：仅发送方与接收方可见
            if target_id == from_peer or target_id not in room.peers:
                return
            targets = [p for pid, p in room.peers.items() if pid in {from_peer, target_id}]
            scope = "private"
        else:
            targets = list(room.peers.values())
            scope = "room"
    if not targets:
        return
    await _broadcast(
        targets,
        {
            "type": "chat",
            "from": from_peer,
            "to": target_id,
            "scope": scope,
            "display_name": display_name,
            "role_label": role,
            "text": body,
            "ts": int(time.time() * 1000),
        },
    )


async def _broadcast(peers: list[_Peer], message: dict) -> None:
    for peer in peers:
        try:
            await peer.ws.send_json(message)
        except Exception:  # noqa: BLE001
            logger.debug("broadcast failed peer=%s", peer.peer_id)


async def start_signal_runtime() -> None:
    """信令状态按 WebSocket 连接惰性创建，保留启动钩子供应用生命周期调用。"""
    return


async def stop_signal_runtime() -> None:
    """当前信令不持久化后台连接；关闭时由 WebSocket 断开清理房间成员。"""
    return
