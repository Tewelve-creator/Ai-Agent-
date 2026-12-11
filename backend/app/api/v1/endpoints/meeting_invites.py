"""会议邀请：上级广播会议号（不绑交办）。"""

from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.auth import get_owner_id
from app.core.rate_limit import check_rate_limit
from app.services import meeting_invite_service as invite_svc

router = APIRouter()


class BroadcastMeetingRequest(BaseModel):
    title: str = Field("内部即时会议", max_length=200)
    text: str = Field("", max_length=500)
    meeting_code: str = Field("", max_length=32)
    join_url: str = Field("", max_length=500)
    room_name: str = Field("", max_length=120)
    from_label: str = Field("", max_length=40)
    scope: str = Field("all_demo_staff", description="all_demo_staff|custom")
    target_owner_ids: list[str] = Field(default_factory=list)


@router.post("/broadcast", summary="上级下发会议号给下属（平台广播）")
async def broadcast_meeting(
    body: BroadcastMeetingRequest,
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "meeting:broadcast")
    data = invite_svc.broadcast_meeting_invite(
        from_owner_id=owner_id,
        from_label=body.from_label,
        title=body.title,
        meeting_code=body.meeting_code,
        join_url=body.join_url,
        room_name=body.room_name,
        text=body.text,
        target_owner_ids=body.target_owner_ids,
        scope=body.scope,
    )
    if data["target_count"] <= 0:
        raise HTTPException(status_code=400, detail="没有可下发的下属账号")
    return {"code": 0, "message": "ok", "data": data}


@router.get("", summary="我收到的会议邀请")
@router.get("/", summary="我收到的会议邀请")
async def list_my_meeting_invites(
    unread_only: bool = Query(True),
    owner_id: str = Depends(get_owner_id),
):
    items = invite_svc.list_meeting_invites(owner_id, unread_only=unread_only)
    return {
        "code": 0,
        "message": "ok",
        "data": {"items": items, "total": len(items)},
    }


@router.post("/{invite_id}/ack", summary="确认已读会议邀请")
async def ack_meeting_invite(
    invite_id: str,
    owner_id: str = Depends(get_owner_id),
):
    ok = invite_svc.ack_meeting_invite(owner_id, invite_id)
    if not ok:
        raise HTTPException(status_code=404, detail="邀请不存在")
    return {"code": 0, "message": "ok", "data": {"acked": True}}
