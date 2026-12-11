"""日程视频会议：房间名、入会窗口、历史会话与录制。"""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.rbac import meeting_permissions_for_role
from app.models.calendar import CalendarEvent, CalendarVideoSession
from app.schemas.calendar import (
    CalendarEventCreate,
    CalendarEventOut,
    VideoHistoryData,
    VideoInstantRequest,
    VideoRoomOut,
    VideoRoomsData,
    VideoSessionOut,
)
from app.services import minio_service
from app.services.calendar_service import CalendarService

DEFAULT_MEETING_PERMISSIONS = [
    "meeting:create",
    "meeting:host",
    "meeting:join",
    "meeting:share",
    "calendar:write",
]

# 开始前可提前入会 / 结束后仍可入会的缓冲
JOIN_EARLY_MINUTES = 15
JOIN_LATE_MINUTES = 30

_MEET_CODE_RE = re.compile(r"\[\[mc:(\d{9})\]\]")


def jitsi_domain() -> str:
    return (get_settings().jitsi_domain or "meet.jit.si").strip().rstrip("/")


def ice_servers() -> list[dict]:
    """STUN + 可选 TURN，供前端 RTCPeerConnection 使用。

    TURN 若写成 turn:127.0.0.1，另一台电脑无法打通；当 WEBRTC_TURN_EXTERNAL_IP
    为非回环地址时，自动把 TURN host 替换为该 IP。
    """
    servers: list[dict] = [
        {"urls": "stun:stun.l.google.com:19302"},
        {"urls": "stun:stun1.l.google.com:19302"},
    ]
    settings = get_settings()
    turn = (settings.webrtc_turn_url or "").strip()
    ext_ip = (settings.webrtc_turn_external_ip or "").strip()
    if turn and ext_ip and ext_ip not in {"127.0.0.1", "localhost", "::1"}:
        # turn:127.0.0.1:3478 → turn:192.168.x.x:3478
        turn = re.sub(
            r"^(turns?:)(127\.0\.0\.1|localhost)(:\d+)?",
            rf"\g<1>{ext_ip}\g<3>",
            turn,
            flags=re.IGNORECASE,
        )
    if turn:
        entry: dict = {"urls": turn}
        user = (settings.webrtc_turn_username or "").strip()
        cred = (settings.webrtc_turn_credential or "").strip()
        if user:
            entry["username"] = user
            entry["credential"] = cred
        servers.append(entry)
    return servers


def _perms(role: str | None = None) -> list[str]:
    if role is None:
        return list(DEFAULT_MEETING_PERMISSIONS)
    return meeting_permissions_for_role(role)


def meeting_code_random() -> str:
    """9 位随机会议号（100000000–999999999）。"""
    return f"{secrets.randbelow(900_000_000) + 100_000_000:09d}"


def normalize_meeting_code(raw: str) -> str:
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    return digits.zfill(9)[-9:] if digits else ""


def format_meeting_code(code: str) -> str:
    digits = normalize_meeting_code(code)
    if len(digits) != 9:
        return digits
    return f"{digits[:3]} {digits[3:6]} {digits[6:]}"


def extract_meeting_code(description: str | None) -> str:
    m = _MEET_CODE_RE.search(description or "")
    return m.group(1) if m else ""


def embed_meeting_code(description: str | None, code: str) -> str:
    digits = normalize_meeting_code(code)
    base = _MEET_CODE_RE.sub("", description or "").rstrip()
    if not digits:
        return base
    return f"{base}\n[[mc:{digits}]]".strip() if base else f"[[mc:{digits}]]"


def room_name_for_code(code: str) -> str:
    digits = normalize_meeting_code(code)
    return f"aioffice-m-{digits}" if digits else "aioffice-m-unknown"


def build_join_url(room_name: str, *, display_name: str = "", meeting_code: str = "") -> str:
    domain = jitsi_domain()
    if meeting_code:
        return f"https://{domain}/{quote(meeting_code, safe='')}"
    base = f"https://{domain}/{quote(room_name, safe='')}"
    if display_name.strip():
        return f'{base}#userInfo.displayName="{quote(display_name.strip())}"'
    return base


def _aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def join_window(start_at: datetime, end_at: datetime, *, now: datetime | None = None) -> tuple[bool, str]:
    """返回 (是否可入会, 提示文案)。"""
    now = _aware(now or datetime.now(timezone.utc))
    start = _aware(start_at)
    end = _aware(end_at)
    open_at = start - timedelta(minutes=JOIN_EARLY_MINUTES)
    close_at = end + timedelta(minutes=JOIN_LATE_MINUTES)
    if now < open_at:
        local = start.astimezone()
        return False, f"未开始，请于 {local.strftime('%m-%d %H:%M')} 前后入会"
    if now > close_at:
        return False, "会议已结束"
    if now < start:
        return True, "即将开始，可提前入会"
    if now <= end:
        return True, "进行中"
    return True, "已过结束时间，仍可短暂入会"


def duration_label(seconds: int) -> str:
    sec = max(0, int(seconds or 0))
    if sec < 60:
        return f"{sec} 秒"
    minutes = sec // 60
    rem = sec % 60
    if minutes < 60:
        return f"{minutes} 分钟" + (f"{rem} 秒" if rem else "")
    hours = minutes // 60
    minutes = minutes % 60
    return f"{hours} 小时{minutes} 分钟" if minutes else f"{hours} 小时"


def room_from_event(
    event: CalendarEventOut,
    *,
    display_name: str = "",
    meeting_code: str = "",
    role: str | None = None,
) -> VideoRoomOut:
    code = normalize_meeting_code(meeting_code) or extract_meeting_code(event.description)
    if not code:
        code = meeting_code_random()
    room = room_name_for_code(code)
    joinable, hint = join_window(event.start_at, event.end_at)
    return VideoRoomOut(
        event_id=event.id,
        title=event.title,
        start_at=event.start_at,
        end_at=event.end_at,
        room_name=room,
        join_url=build_join_url(room, display_name=display_name, meeting_code=code),
        meeting_code=code,
        source=event.source or "manual",
        joinable=joinable,
        join_hint=hint,
        permissions=_perms(role),
        ice_servers=ice_servers(),
    )


async def _ensure_event_meeting_code(db: AsyncSession, event_id: int) -> str:
    row = await db.scalar(select(CalendarEvent).where(CalendarEvent.id == event_id))
    if not row:
        return meeting_code_random()
    existing = extract_meeting_code(row.description)
    if existing:
        return existing
    code = meeting_code_random()
    row.description = embed_meeting_code(row.description, code)
    await db.commit()
    return code


async def list_day_rooms(
    svc: CalendarService,
    *,
    day: datetime,
    display_name: str = "",
    account_email: str | None = None,
    role: str | None = None,
) -> VideoRoomsData:
    if day.tzinfo is None:
        day = day.replace(tzinfo=timezone.utc)
    day_start = day.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1) - timedelta(microseconds=1)
    listed = await svc.list_events(
        start=day_start,
        end=day_end,
        account_email=account_email,
    )
    rooms: list[VideoRoomOut] = []
    for e in listed.items:
        code = extract_meeting_code(e.description)
        if not code:
            code = await _ensure_event_meeting_code(svc.db, e.id)
            e = await svc.get_event(e.id) or e
        rooms.append(
            room_from_event(e, display_name=display_name, meeting_code=code, role=role)
        )
    return VideoRoomsData(
        day=day_start.date().isoformat(),
        rooms=rooms,
        permissions=_perms(role),
    )


async def get_event_room(
    svc: CalendarService,
    event_id: int,
    *,
    display_name: str = "",
    role: str | None = None,
) -> VideoRoomOut | None:
    event = await svc.get_event(event_id)
    owned = event is not None
    if not event:
        # 跨账号只读：可看已有会议号入会，绝不写他人日程
        row = await svc.db.scalar(select(CalendarEvent).where(CalendarEvent.id == event_id))
        if not row:
            return None
        event = CalendarEventOut.model_validate(row)
    code = extract_meeting_code(event.description)
    if not code:
        if not owned:
            return None
        code = await _ensure_event_meeting_code(svc.db, event_id)
        refreshed = await svc.get_event(event_id)
        if refreshed:
            event = refreshed
    room = room_from_event(event, display_name=display_name, meeting_code=code, role=role)
    # 视频入会：第二人不应被日程窗口卡死（主持人可能仍在会中）
    if (event.source or "") == "video" or extract_meeting_code(event.description):
        return room.model_copy(update={"joinable": True, "join_hint": room.join_hint or "进行中"})
    return room


async def create_instant_room(
    svc: CalendarService,
    payload: VideoInstantRequest,
    *,
    owner_id: str,
    display_name: str = "",
    role: str | None = None,
) -> VideoRoomOut:
    _ = owner_id
    now = datetime.now(timezone.utc)
    duration = max(15, min(int(payload.duration_minutes or 60), 480))
    end_at = now + timedelta(minutes=duration)
    title = (payload.title or "").strip() or "即时视频会议"
    code = meeting_code_random()

    if payload.create_calendar_event:
        created = await svc.create_event(
            CalendarEventCreate(
                title=title,
                start_at=now,
                end_at=end_at,
                location="视频会议",
                participants="",
                send_invite=False,
                source="video",
                event_type="my",
                color="#246BFE",
                account_email=payload.account_email or "",
                description=embed_meeting_code("由即时视频会议自动创建", code),
            )
        )
        return room_from_event(
            created, display_name=display_name, meeting_code=code, role=role
        )

    room = room_name_for_code(code)
    joinable, hint = join_window(now, end_at, now=now)
    return VideoRoomOut(
        event_id=None,
        title=title,
        start_at=now,
        end_at=end_at,
        room_name=room,
        join_url=build_join_url(room, display_name=display_name, meeting_code=code),
        meeting_code=code,
        source="video",
        joinable=joinable,
        join_hint=hint,
        permissions=_perms(role),
        ice_servers=ice_servers(),
    )


async def get_room_by_meeting_code(
    db: AsyncSession,
    *,
    code: str,
    display_name: str = "",
    role: str | None = None,
) -> VideoRoomOut | None:
    """凭会议号入会（可跨账号，等同 Zoom 会议号）。"""
    digits = normalize_meeting_code(code)
    if len(digits) != 9:
        return None

    marker = f"[[mc:{digits}]]"
    row = await db.scalar(
        select(CalendarEvent)
        .where(CalendarEvent.description.contains(marker))
        .order_by(CalendarEvent.id.desc())
    )
    if row:
        event = CalendarEventOut.model_validate(row)
        room = room_from_event(
            event, display_name=display_name, meeting_code=digits, role=role
        )
        # 会议号入会不因日程「未开始/已结束」挡第二人；信令房间仍可进
        return room.model_copy(update={"joinable": True, "join_hint": "进行中"})

    # 无落库日程的即时会：仍可用会议号进入同一信令房间
    room_name = room_name_for_code(digits)
    now = datetime.now(timezone.utc)
    end_at = now + timedelta(hours=2)
    return VideoRoomOut(
        event_id=None,
        title="视频会议",
        start_at=now - timedelta(minutes=5),
        end_at=end_at,
        room_name=room_name,
        join_url=build_join_url(room_name, display_name=display_name, meeting_code=digits),
        meeting_code=digits,
        source="video",
        joinable=True,
        join_hint="进行中",
        permissions=_perms(role),
        ice_servers=ice_servers(),
    )


def _session_out(row: CalendarVideoSession) -> VideoSessionOut:
    return VideoSessionOut(
        id=row.id,
        title=row.title,
        room_name=row.room_name,
        event_id=row.event_id,
        started_at=row.started_at,
        ended_at=row.ended_at,
        duration_seconds=row.duration_seconds,
        duration_label=duration_label(row.duration_seconds),
        has_recording=bool((row.recording_key or "").strip()),
        account_email=row.account_email or "",
    )


async def list_history(
    db: AsyncSession,
    *,
    owner_id: str,
    limit: int = 30,
) -> VideoHistoryData:
    stmt = (
        select(CalendarVideoSession)
        .where(CalendarVideoSession.owner_id == owner_id)
        .order_by(CalendarVideoSession.ended_at.desc())
        .limit(max(1, min(limit, 100)))
    )
    rows = (await db.scalars(stmt)).all()
    items = [_session_out(r) for r in rows]
    return VideoHistoryData(items=items, total=len(items))


async def create_session(
    db: AsyncSession,
    *,
    owner_id: str,
    title: str,
    room_name: str,
    event_id: int | None,
    started_at: datetime,
    ended_at: datetime,
    duration_seconds: int,
    account_email: str,
    recording_bytes: bytes | None,
    recording_content_type: str = "video/webm",
) -> VideoSessionOut:
    started = _aware(started_at)
    ended = _aware(ended_at)
    if ended < started:
        ended = started
    duration = max(0, int(duration_seconds or (ended - started).total_seconds()))
    recording_key = ""
    if recording_bytes:
        key = f"calendar-video/{owner_id}/{secrets.token_hex(8)}.webm"
        try:
            minio_service.upload_bytes(
                object_key=key,
                data=recording_bytes,
                content_type=recording_content_type or "video/webm",
            )
            recording_key = key
        except Exception:
            # 录制上传失败仍保存历史时长
            recording_key = ""

    row = CalendarVideoSession(
        owner_id=owner_id,
        title=(title or "").strip() or "视频会议",
        room_name=(room_name or "").strip(),
        event_id=event_id,
        started_at=started,
        ended_at=ended,
        duration_seconds=duration,
        recording_key=recording_key,
        account_email=(account_email or "").strip().lower(),
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _session_out(row)


async def get_session(
    db: AsyncSession,
    *,
    owner_id: str,
    session_id: int,
) -> CalendarVideoSession | None:
    return await db.scalar(
        select(CalendarVideoSession).where(
            CalendarVideoSession.id == session_id,
            CalendarVideoSession.owner_id == owner_id,
        )
    )


async def delete_session(
    db: AsyncSession,
    *,
    owner_id: str,
    session_id: int,
) -> bool:
    row = await get_session(db, owner_id=owner_id, session_id=session_id)
    if not row:
        return False
    recording_key = (row.recording_key or "").strip()
    await db.delete(row)
    await db.commit()
    if recording_key:
        minio_service.delete_object(recording_key)
    return True
