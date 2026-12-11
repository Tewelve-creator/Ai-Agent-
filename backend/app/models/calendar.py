"""日程管理 - SQLAlchemy ORM"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CalendarEvent(Base):
    __tablename__ = "calendar_events"
    __table_args__ = {"comment": "日程管理业务表（张博洋模块）"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, default="", index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, comment="标题")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", comment="描述")
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    event_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="my", comment="my/team/room/important/personal"
    )
    color: Mapped[str] = mapped_column(String(32), nullable=False, default="#246BFE")
    participants: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    send_invite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    related_email_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    related_oa_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    account_email: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", index=True, comment="所属登录邮箱"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CalendarVideoSession(Base):
    """已结束的视频会议历史（含时长与可选录制）。"""

    __tablename__ = "calendar_video_sessions"
    __table_args__ = {"comment": "日程视频会议历史（张博洋模块）"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, default="", index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    room_name: Mapped[str] = mapped_column(String(128), nullable=False, default="", index=True)
    event_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recording_key: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    account_email: Mapped[str] = mapped_column(String(255), nullable=False, default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
