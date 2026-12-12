"""实时通道：站内通知 + OA 待办变更的 WebSocket 推送端点。

浏览器无法在 WebSocket 握手时自定义请求头，故沿用项目已有的
query 传参鉴权方式（X-Owner-Id / X-Owner-Ticket 等效为 owner_id / ticket）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect

from app.core.auth import normalize_owner_id
from app.core.owner_ticket import role_from_ticket, verify_owner_ticket
from app.core.rbac import ROLE_EMPLOYEE, has_permission, normalize_role
from app.services.rbac_assignment import get_assigned_role_for_owner_id, get_role_for_owner_id
from app.services.realtime_hub import hub

logger = logging.getLogger(__name__)

router = APIRouter()

HEARTBEAT_SECONDS = 25


def _resolve_role(owner_id: str, ticket: str) -> str:
    """与 HTTP 侧 get_demo_role 保持一致：管理员锁定 > 票内 claim > 登录记录 > employee。"""
    return (
        get_assigned_role_for_owner_id(owner_id)
        or role_from_ticket(owner_id, ticket)
        or get_role_for_owner_id(owner_id)
        or ROLE_EMPLOYEE
    )


@router.websocket("/ws")
async def realtime_ws(
    websocket: WebSocket,
    owner_id: str = Query(...),
    ticket: str = Query(...),
    role: str = Query("", description="兼容旧客户端，不参与鉴权"),
) -> None:
    """通知/待办实时推送。客户端连上后由服务端事件驱动，无需轮询。"""
    _ = role  # 角色一律服务端解析，忽略 query 伪造
    try:
        oid = normalize_owner_id(owner_id)
    except HTTPException:
        await websocket.close(code=4401)
        return
    if not verify_owner_ticket(oid, ticket):
        await websocket.close(code=4401)
        return

    resolved_role = _resolve_role(oid, ticket)
    if not has_permission(resolved_role, "oa:view"):
        # 只看通知无需审批权；无 oa 查看权限的账号仍可接收通用通知，此处仅记录
        logger.info("realtime connected without oa:view role=%s", resolved_role)

    await websocket.accept()
    await hub.register(websocket, owner_id=oid, role=resolved_role)
    try:
        await websocket.send_json(
            {
                "type": "ready",
                "data": {
                    "owner_id": oid,
                    "role": normalize_role(resolved_role),
                    "heartbeat": HEARTBEAT_SECONDS,
                },
            }
        )
        while True:
            message = await websocket.receive_text()
            if (message or "").strip().lower() in {"ping", "heartbeat"}:
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:  # 客户端异常断开
        logger.info("realtime ws closed unexpectedly owner=%s", oid, exc_info=True)
    finally:
        await hub.unregister(websocket, owner_id=oid)
