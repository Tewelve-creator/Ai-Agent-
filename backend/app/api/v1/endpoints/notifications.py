"""站内通知 API：服务端审批事件驱动，WebSocket 实时推送 + HTTP 兜底拉取。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_demo_role, get_owner_id
from app.db.session import get_db
from app.schemas.common import ApiResponse
from app.services import notification_service

router = APIRouter()


def _serialize(row):
    """与 WebSocket 推送共用同一结构，避免前端两套字段。"""
    return notification_service.to_client_payload(row)


@router.get("", response_model=ApiResponse[dict], summary="我的通知列表")
async def list_notifications(
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    rows = await notification_service.list_notifications(
        db, owner_id=owner_id, role=role, limit=limit
    )
    unread = await notification_service.unread_count(db, owner_id=owner_id, role=role)
    return ApiResponse(
        data={
            "items": [_serialize(r) for r in rows],
            "unread": unread,
        }
    )


@router.get("/unread", response_model=ApiResponse[dict], summary="未读通知数")
async def unread_count(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    count = await notification_service.unread_count(db, owner_id=owner_id, role=role)
    return ApiResponse(data={"count": count})


@router.post("/{notification_id}/read", response_model=ApiResponse[dict], summary="标记通知已读")
async def mark_read(
    notification_id: int,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    ok = await notification_service.mark_read(
        db, notification_id, owner_id=owner_id, role=role
    )
    return ApiResponse(data={"ok": ok})


@router.post("/read-all", response_model=ApiResponse[dict], summary="全部标记已读")
async def mark_all_read(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    count = await notification_service.mark_all_read(db, owner_id=owner_id, role=role)
    return ApiResponse(data={"count": count})
