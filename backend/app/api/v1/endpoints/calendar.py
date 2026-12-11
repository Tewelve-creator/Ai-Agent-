"""日程管理 API - Router -> CalendarService / calendar_agent -> Model"""

from datetime import date, datetime, time, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import calendar_agent
from app.core.auth import get_owner_id, normalize_owner_id, require_perm
from app.core.owner_ticket import verify_owner_ticket
from app.core.rbac import has_permission
from app.db.session import get_db
from app.schemas.calendar import (
    AiCreateRequest,
    CalendarEventCreate,
    CalendarEventOut,
    CalendarEventUpdate,
    CalendarListData,
    MeetingOut,
    MeetingStatus,
    SuggestSlotRequest,
    VideoHistoryData,
    VideoInstantRequest,
    VideoMinutesRequest,
    VideoRoomOut,
    VideoRoomsData,
    VideoSessionOut,
)
from app.schemas.common import ApiResponse, TaskResult
from app.services.calendar_service import CalendarService
from app.services import calendar_video
from app.services import calendar_video_signal as video_signal
from app.services import minio_service

router = APIRouter()


def _day_start(d: date | datetime | None) -> datetime | None:
    if d is None:
        return None
    if isinstance(d, datetime):
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _day_end(d: date | datetime | None) -> datetime | None:
    if d is None:
        return None
    if isinstance(d, datetime):
        dt = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        if dt.hour == 0 and dt.minute == 0 and dt.second == 0 and dt.microsecond == 0:
            return datetime.combine(dt.date(), time(23, 59, 59), tzinfo=timezone.utc)
        return dt
    return datetime.combine(d, time(23, 59, 59), tzinfo=timezone.utc)


@router.get("", response_model=ApiResponse[CalendarListData], summary="日程列表")
async def list_events(
    start: datetime | None = Query(None),
    end: datetime | None = Query(None),
    event_type: list[str] | None = Query(None),
    keyword: str | None = Query(None),
    account_email: str | None = Query(None, description="当前登录邮箱，用于隔离日程"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    data = await CalendarService(db, owner_id).list_events(
        start=start,
        end=end,
        event_types=event_type,
        keyword=keyword,
        account_email=account_email,
    )
    return ApiResponse(data=data)


@router.get(
    "/meetings",
    response_model=ApiResponse[list[MeetingOut]],
    summary="会议列表（跨模块：梁孟帅 Assistant 总结用）",
)
async def list_meetings(
    start_date: date | None = Query(None, description="开始日期 YYYY-MM-DD（含当天）"),
    end_date: date | None = Query(None, description="结束日期 YYYY-MM-DD（含当天）"),
    status: MeetingStatus | None = Query(
        None, description="upcoming / ongoing / completed"
    ),
    account_email: str | None = Query(None, description="当前登录邮箱"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    """
    供 AI 办公助手拉取会议并自动总结。
    - 无鉴权头要求（与现有 /calendar 一致，同进程内调用即可）
    - content 为可总结的会议记录文本（含标题/时间/地点/参会人/纪要）
    """
    data = await CalendarService(db, owner_id).list_meetings(
        start_date=_day_start(start_date),
        end_date=_day_end(end_date),
        status=status,
        account_email=account_email,
    )
    return ApiResponse(data=data)


@router.post("/check-conflict", response_model=ApiResponse[dict], summary="冲突检测（规则版）")
async def check_conflict(
    start_at: datetime = Query(...),
    end_at: datetime = Query(...),
    exclude_id: int | None = Query(None),
    account_email: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    data = await CalendarService(db, owner_id).check_conflicts(
        start_at, end_at, exclude_id, account_email=account_email
    )
    return ApiResponse(data=data)


@router.post("/suggest-slot", response_model=TaskResult, summary="AI 时段推荐")
async def suggest_slot(payload: SuggestSlotRequest, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    svc = CalendarService(db, owner_id)
    day_start = payload.day.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start.replace(hour=23, minute=59, second=59)
    listed = await svc.list_events(
        start=day_start, end=day_end, account_email=payload.account_email or None
    )
    events = (
        []
        if payload.reschedule
        else [{"start_at": i.start_at, "end_at": i.end_at, "title": i.title} for i in listed.items]
    )
    return await calendar_agent.suggest_slots(
        events=events,
        day=payload.day,
        duration_minutes=payload.duration_minutes,
        title_hint=payload.title_hint,
        max_slots=payload.max_slots,
        reschedule=payload.reschedule,
    )


@router.post("/ai-create", response_model=TaskResult, summary="自然语言创建日程")
async def ai_create(payload: AiCreateRequest, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    result = await calendar_agent.ai_create_from_text(
        text=payload.text, base_day=payload.base_day
    )
    draft = (result.output or {}).get("draft") or {}
    if payload.auto_create and draft.get("start_at") and draft.get("end_at"):
        start_at = datetime.fromisoformat(str(draft["start_at"]).replace("Z", "+00:00"))
        end_at = datetime.fromisoformat(str(draft["end_at"]).replace("Z", "+00:00"))
        svc = CalendarService(db, owner_id)
        conflict = await svc.check_conflicts(start_at, end_at)
        if conflict.get("has_conflict"):
            result.output["conflict"] = conflict
            result.next_action = "存在时段冲突，请确认后手动创建"
            return result
        created = await svc.create_event(
            CalendarEventCreate(
                title=str(draft.get("title") or "AI 日程"),
                start_at=start_at,
                end_at=end_at,
                location=str(draft.get("location") or ""),
                participants=str(draft.get("participants") or ""),
                source="ai",
                event_type="my",
            )
        )
        result.output["created"] = created.model_dump(mode="json")
        result.next_action = "已创建日程，可继续发送邀请"
    return result


@router.get(
    "/video/rooms",
    response_model=ApiResponse[VideoRoomsData],
    summary="当日可入会视频房间列表",
)
async def list_video_rooms(
    day: datetime | None = Query(None, description="目标日，默认今天"),
    display_name: str = Query("", description="入会显示名"),
    account_email: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(require_perm("meeting:join")),
):
    target = day or datetime.now(timezone.utc)
    data = await calendar_video.list_day_rooms(
        CalendarService(db, owner_id),
        day=target,
        display_name=display_name,
        account_email=account_email,
        role=role,
    )
    return ApiResponse(data=data)


@router.get(
    "/video/rooms/{event_id}",
    response_model=ApiResponse[VideoRoomOut],
    summary="按日程获取视频入会信息",
)
async def get_video_room(
    event_id: int,
    display_name: str = Query("", description="入会显示名"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(require_perm("meeting:join")),
):
    data = await calendar_video.get_event_room(
        CalendarService(db, owner_id),
        event_id,
        display_name=display_name,
        role=role,
    )
    if not data:
        raise HTTPException(status_code=404, detail="日程不存在或无权访问")
    return ApiResponse(data=data)


@router.get(
    "/video/code/{meeting_code}",
    response_model=ApiResponse[VideoRoomOut],
    summary="凭会议号获取入会信息",
)
async def get_video_room_by_code(
    meeting_code: str,
    display_name: str = Query("", description="入会显示名"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(require_perm("meeting:join")),
):
    _ = owner_id  # 会议号入会不要求是日程创建者
    data = await calendar_video.get_room_by_meeting_code(
        db,
        code=meeting_code,
        display_name=display_name,
        role=role,
    )
    if not data:
        raise HTTPException(status_code=404, detail="会议号无效或不存在")
    return ApiResponse(data=data)


@router.post(
    "/video/instant",
    response_model=ApiResponse[VideoRoomOut],
    summary="创建即时视频会议",
)
async def create_instant_video(
    payload: VideoInstantRequest,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(require_perm("meeting:create")),
):
    data = await calendar_video.create_instant_room(
        CalendarService(db, owner_id),
        payload,
        owner_id=owner_id,
        display_name=payload.display_name,
        role=role,
    )
    return ApiResponse(message="ok", data=data)


@router.get(
    "/video/ice",
    response_model=ApiResponse[dict],
    summary="WebRTC ICE 服务器（STUN/TURN）",
)
async def video_ice_servers(role: str = Depends(require_perm("meeting:join"))):
    _ = role
    from app.core.config import get_settings

    settings = get_settings()
    turn = (settings.webrtc_turn_url or "").strip()
    ext = (settings.webrtc_turn_external_ip or "").strip()
    # 局域网入会：把建议打开的前端地址告诉客户端（邀请链接用，避免 localhost）
    lan_join_origin = ""
    if ext and ext not in {"127.0.0.1", "localhost", "::1"}:
        # 局域网需 https，否则浏览器禁用 getUserMedia
        lan_join_origin = f"https://{ext}:5173"
    return ApiResponse(
        data={
            "ice_servers": calendar_video.ice_servers(),
            "turn_configured": bool(turn),
            "lan_join_origin": lan_join_origin,
            "lan_host": ext if lan_join_origin else "",
        }
    )


@router.post(
    "/video/minutes",
    response_model=ApiResponse[dict],
    summary="根据会议信息生成 AI 纪要草稿",
)
async def video_ai_minutes(
    payload: VideoMinutesRequest,
    role: str = Depends(require_perm("meeting:join")),
):
    _ = role
    title = (payload.title or "").strip() or "即时视频会议"
    participants = [p.strip() for p in payload.participants if (p or "").strip()][:30]
    chat_lines = [c.strip() for c in payload.chat_lines if (c or "").strip()][:80]
    duration = max(0, int(payload.duration_seconds or 0))
    mins = duration // 60
    secs = duration % 60
    duration_label = f"{mins} 分 {secs:02d} 秒" if mins else f"{secs} 秒"

    fallback = (
        f"# {title} · 会议纪要\n\n"
        f"- 时长：{duration_label}\n"
        f"- 参会：{'、'.join(participants) if participants else '（未记录）'}\n\n"
        "## 讨论要点\n"
        + (
            "\n".join(f"- {line}" for line in chat_lines[:12])
            if chat_lines
            else "- （会中暂无聊天记录，可补充讨论结论）\n"
        )
        + "\n## 待办事项\n- （请根据讨论补充负责人与截止时间）\n"
    )

    prompt = (
        "请根据以下视频会议信息，写一份简洁中文会议纪要（Markdown）。"
        "包含：会议主题、时长、参会人、讨论要点、待办（若聊天里能推断则写出，否则给占位）。"
        "不要编造不存在的事实；语气正式简练。\n\n"
        f"标题：{title}\n"
        f"时长：{duration_label}\n"
        f"参会人：{('、'.join(participants) if participants else '未提供')}\n"
        f"聊天摘录：\n"
        + ("\n".join(chat_lines) if chat_lines else "（无）")
    )

    source = "template"
    markdown = fallback
    model_hint = ""
    try:
        from app.services import llm_service

        text = await llm_service.chat_meeting_minutes(
            prompt,
            system="你是办公会议纪要助手，只输出 Markdown 纪要正文，不要前言后语。",
        )
        cleaned = (text or "").strip()
        if cleaned:
            markdown = cleaned
            source = "llm"
            model, _, base = llm_service._resolve_meeting_llm_credentials()
            model_hint = model or ""
            if "bigmodel.cn" in (base or "").lower():
                source = "zhipu"
    except Exception as exc:  # noqa: BLE001
        import logging

        logging.getLogger("app.calendar").warning("video minutes LLM failed: %s", exc)

    return ApiResponse(
        message="ok",
        data={
            "markdown": markdown,
            "source": source,
            "title": title,
            "model": model_hint,
        },
    )


@router.get(
    "/video/history",
    response_model=ApiResponse[VideoHistoryData],
    summary="视频会议历史（含时长）",
)
async def video_history(
    limit: int = Query(30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    data = await calendar_video.list_history(db, owner_id=owner_id, limit=limit)
    return ApiResponse(data=data)


@router.post(
    "/video/sessions",
    response_model=ApiResponse[VideoSessionOut],
    summary="结束会议并保存历史（可选上传录制）",
)
async def save_video_session(
    title: str = Form(""),
    room_name: str = Form(...),
    event_id: int | None = Form(None),
    started_at: str = Form(...),
    ended_at: str = Form(...),
    duration_seconds: int = Form(0),
    account_email: str = Form(""),
    recording: UploadFile | None = File(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    def _parse(ts: str) -> datetime:
        raw = (ts or "").strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    blob: bytes | None = None
    ctype = "video/webm"
    if recording is not None:
        blob = await recording.read()
        ctype = recording.content_type or "video/webm"
        if blob and len(blob) > 80 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="录制文件过大（上限 80MB）")

    data = await calendar_video.create_session(
        db,
        owner_id=owner_id,
        title=title,
        room_name=room_name,
        event_id=event_id,
        started_at=_parse(started_at),
        ended_at=_parse(ended_at),
        duration_seconds=duration_seconds,
        account_email=account_email,
        recording_bytes=blob if blob else None,
        recording_content_type=ctype,
    )
    return ApiResponse(message="ok", data=data)


@router.get(
    "/video/sessions/{session_id}/recording",
    summary="回放会议录制",
)
async def play_video_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    row = await calendar_video.get_session(db, owner_id=owner_id, session_id=session_id)
    if not row:
        raise HTTPException(status_code=404, detail="会议记录不存在")
    if not (row.recording_key or "").strip():
        raise HTTPException(status_code=404, detail="该会议没有录制回放")
    try:
        data = minio_service.download_bytes(row.recording_key)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=404, detail=f"录制文件不可用：{exc}") from exc
    return Response(content=data, media_type="video/webm")


@router.delete(
    "/video/sessions/{session_id}",
    response_model=ApiResponse[dict],
    summary="删除视频会议历史",
)
async def delete_video_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    ok = await calendar_video.delete_session(db, owner_id=owner_id, session_id=session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="会议记录不存在")
    return ApiResponse(message="deleted", data={"id": session_id})


@router.websocket("/video/ws/{room_name}")
async def video_signal_ws(
    websocket: WebSocket,
    room_name: str,
    owner_id: str = Query(...),
    ticket: str = Query(...),
    display_name: str = Query(""),
    role: str = Query("employee"),
    peer_id: str = Query("", description="断线重连时携带原 peer_id"),
):
    """本站 WebRTC 信令：会议画面在前端弹层内打开（不依赖第三方 iframe）。"""
    if not video_signal.valid_room_name(room_name):
        await websocket.close(code=4400)
        return
    try:
        oid = normalize_owner_id(owner_id)
    except HTTPException:
        await websocket.close(code=4401)
        return
    if not verify_owner_ticket(oid, ticket):
        await websocket.close(code=4401)
        return
    # 角色：管理员锁定 > 票内 claim > 登录记录；忽略客户端 query 伪造
    from app.core.owner_ticket import role_from_ticket
    from app.core.rbac import ROLE_EMPLOYEE, role_label as rbac_role_label
    from app.services.rbac_assignment import (
        get_assigned_role_for_owner_id,
        get_role_for_owner_id,
    )

    _ = role  # 兼容旧 query，不参与鉴权
    bound_role = (
        get_assigned_role_for_owner_id(oid)
        or role_from_ticket(oid, ticket)
        or get_role_for_owner_id(oid)
        or ROLE_EMPLOYEE
    )
    if not has_permission(bound_role, "meeting:join"):
        await websocket.close(code=4403)
        return

    await websocket.accept()
    prefer = peer_id.strip() if video_signal.valid_peer_id(peer_id) else video_signal.new_peer_id()
    name = (display_name or "").strip() or f"用户{oid[-4:]}"
    peer_role_label = rbac_role_label(bound_role)
    active_peer_id = prefer
    try:
        resolved_peer_id, others, host_peer_id, is_host, reclaimed = await video_signal.join_room(
            room_name=room_name,
            peer_id=prefer,
            owner_id=oid,
            display_name=name,
            ws=websocket,
        )
        active_peer_id = resolved_peer_id
        await websocket.send_json(
            {
                "type": "welcome",
                "peer_id": active_peer_id,
                "peers": others,
                "room_name": room_name,
                "host_peer_id": host_peer_id,
                "is_host": is_host,
                "reclaimed": reclaimed,
            }
        )
        if not reclaimed:
            await video_signal.announce_join(room_name, active_peer_id, name, oid)

        while True:
            raw = await websocket.receive_json()
            msg_type = str(raw.get("type") or "")
            if msg_type in {"offer", "answer", "ice"}:
                await video_signal.relay(room_name, active_peer_id, raw)
            elif msg_type == "end-meeting":
                await video_signal.end_meeting(room_name, active_peer_id)
            elif msg_type == "transfer-host":
                to_peer = str(raw.get("to") or raw.get("peer_id") or "")
                if to_peer:
                    ok = await video_signal.transfer_host(room_name, active_peer_id, to_peer)
                    if not ok:
                        try:
                            await websocket.send_json(
                                {"type": "error", "message": "无法转交主持人"}
                            )
                        except Exception:
                            pass
            elif msg_type == "media-state":
                await video_signal.set_media_state(
                    room_name,
                    active_peer_id,
                    cam_on=raw.get("cam_on") if "cam_on" in raw else None,
                    mic_on=raw.get("mic_on") if "mic_on" in raw else None,
                    sharing=raw.get("sharing") if "sharing" in raw else None,
                    control=bool(raw.get("control")),
                )
            elif msg_type == "reaction":
                await video_signal.broadcast_reaction(
                    room_name,
                    from_peer=active_peer_id,
                    display_name=name,
                    emoji=str(raw.get("emoji") or ""),
                )
            elif msg_type == "chat":
                await video_signal.broadcast_chat(
                    room_name,
                    from_peer=active_peer_id,
                    display_name=name,
                    text=str(raw.get("text") or ""),
                    role_label=peer_role_label,
                    to_peer=str(raw.get("to") or ""),
                )
            elif msg_type == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        pass
    finally:
        await video_signal.leave_room(room_name, active_peer_id, ws=websocket)


@router.post("", response_model=ApiResponse[CalendarEventOut], summary="创建日程")
async def create_event(
    payload: CalendarEventCreate,
    force: bool = Query(False, description="存在冲突时仍强制创建"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    if payload.end_at <= payload.start_at:
        raise HTTPException(status_code=400, detail="结束时间必须晚于开始时间")
    svc = CalendarService(db, owner_id)
    conflict = await svc.check_conflicts(
        payload.start_at, payload.end_at, account_email=payload.account_email or None
    )
    if conflict.get("has_conflict") and not force:
        titles = [c.title for c in (conflict.get("conflicts") or [])]
        raise HTTPException(
            status_code=409,
            detail={
                "message": conflict.get("message") or "存在时间冲突",
                "conflicts": titles,
                "hint": "确认后可传 force=true 继续创建",
            },
        )
    data = await svc.create_event(payload)
    msg = "created_with_invite" if payload.send_invite else "created"
    return ApiResponse(message=msg, data=data)


@router.get("/{event_id}", response_model=ApiResponse[CalendarEventOut], summary="日程详情")
async def get_event(event_id: int, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    data = await CalendarService(db, owner_id).get_event(event_id)
    if not data:
        raise HTTPException(status_code=404, detail="日程不存在")
    return ApiResponse(data=data)


@router.patch("/{event_id}", response_model=ApiResponse[CalendarEventOut], summary="更新日程")
async def update_event(event_id: int, payload: CalendarEventUpdate, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    data = await CalendarService(db, owner_id).update_event(event_id, payload)
    if not data:
        raise HTTPException(status_code=404, detail="日程不存在")
    return ApiResponse(message="updated", data=data)


@router.delete("/{event_id}", response_model=ApiResponse[dict], summary="删除日程")
async def delete_event(event_id: int, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    ok = await CalendarService(db, owner_id).delete_event(event_id)
    if not ok:
        raise HTTPException(status_code=404, detail="日程不存在")
    return ApiResponse(message="deleted", data={"id": event_id})
