"""日程管理 - Pydantic Schema"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

EventType = Literal["my", "team", "room", "important", "personal"]


class CalendarEventCreate(BaseModel):
    title: str
    description: str = ""
    start_at: datetime
    end_at: datetime
    location: str = ""
    event_type: EventType = "my"
    color: str = "#246BFE"
    participants: str = ""
    send_invite: bool = False
    source: str = "manual"
    related_email_id: int | None = None
    related_oa_id: int | None = None
    account_email: str = Field("", description="所属登录邮箱")


class CalendarEventUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    location: str | None = None
    event_type: EventType | None = None
    color: str | None = None
    participants: str | None = None
    send_invite: bool | None = None
    related_email_id: int | None = None
    related_oa_id: int | None = None


class CalendarEventOut(BaseModel):
    id: int
    title: str
    description: str
    start_at: datetime
    end_at: datetime
    location: str
    event_type: str
    color: str
    participants: str
    send_invite: bool
    source: str
    related_email_id: int | None = None
    related_oa_id: int | None = None
    account_email: str = ""
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class CalendarListData(BaseModel):
    items: list[CalendarEventOut]
    total: int
    today_items: list[CalendarEventOut] = Field(default_factory=list)
    upcoming_items: list[CalendarEventOut] = Field(default_factory=list)
    todos: list[dict] = Field(default_factory=list)
    reminders: list[dict] = Field(default_factory=list)


class SuggestSlotRequest(BaseModel):
    day: datetime = Field(..., description="目标日期（取当天工作时段）")
    duration_minutes: int = Field(60, ge=15, le=480)
    title_hint: str = ""
    max_slots: int = Field(8, ge=1, le=20, description="最多返回空档数")
    reschedule: bool = Field(
        False, description="为 true 时忽略已有日程，按空日历生成理想排期空档"
    )
    account_email: str = Field("", description="所属登录邮箱，隔离冲突检测")


class AiCreateRequest(BaseModel):
    text: str = Field(..., min_length=2, description="自然语言，如：明天下午三点和张伟开会")
    base_day: datetime | None = None
    auto_create: bool = Field(False, description="为 true 时直接落库创建")


MeetingStatus = Literal["upcoming", "ongoing", "completed"]


class MeetingOut(BaseModel):
    """跨模块会议列表项（梁孟帅 Assistant 拉取总结用）"""

    id: str = Field(..., description="会议 ID，形如 meeting-123")
    title: str
    start_time: datetime
    end_time: datetime
    participants: list[str] = Field(default_factory=list)
    content: str = Field("", description="会议记录/纪要文本，供总结")
    status: MeetingStatus
    location: str = ""
    event_type: str = ""


class MeetingListData(BaseModel):
    """兼容：若调用方只消费 data 为数组，见 ApiResponse[list[MeetingOut]]；
    本结构保留扩展字段，当前对外契约为 list。
    """

    items: list[MeetingOut] = Field(default_factory=list)
    total: int = 0


class VideoRoomOut(BaseModel):
    """视频会议室（本站 WebRTC）。permissions 按体验角色裁剪。"""

    event_id: int | None = None
    title: str
    start_at: datetime
    end_at: datetime
    room_name: str
    join_url: str
    meeting_code: str = Field("", description="9 位数字会议号，便于邀请分享")
    source: str = "manual"
    joinable: bool = True
    join_hint: str = ""
    permissions: list[str] = Field(
        default_factory=list,
        description="meeting:create|host|join|share 等",
    )
    ice_servers: list[dict] = Field(
        default_factory=list,
        description="WebRTC ICE（STUN/TURN）",
    )


class VideoRoomsData(BaseModel):
    day: str
    rooms: list[VideoRoomOut] = Field(default_factory=list)
    permissions: list[str] = Field(
        default_factory=list,
        description="当前用户会议相关权限预留字段",
    )


class VideoInstantRequest(BaseModel):
    title: str = Field("", description="即时会议标题")
    duration_minutes: int = Field(60, ge=15, le=480)
    create_calendar_event: bool = Field(
        True, description="为 true 时同时写入一条 source=video 的日程"
    )
    account_email: str = Field("", description="所属账号标识（手机号/邮箱）")
    display_name: str = Field("", description="入会显示名")


class VideoMinutesRequest(BaseModel):
    title: str = Field("", max_length=200, description="会议标题")
    duration_seconds: int = Field(0, ge=0, le=86400)
    participants: list[str] = Field(default_factory=list, description="参会人显示名")
    chat_lines: list[str] = Field(
        default_factory=list,
        description="聊天摘录，如「小王：下午三点前发材料」",
    )


class VideoSessionOut(BaseModel):
    id: int
    title: str
    room_name: str
    event_id: int | None = None
    started_at: datetime
    ended_at: datetime
    duration_seconds: int
    duration_label: str = ""
    has_recording: bool = False
    account_email: str = ""

    model_config = {"from_attributes": True}


class VideoHistoryData(BaseModel):
    items: list[VideoSessionOut] = Field(default_factory=list)
    total: int = 0
