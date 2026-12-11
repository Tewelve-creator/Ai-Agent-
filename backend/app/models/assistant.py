import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    title: Mapped[str] = mapped_column(String(255), default="新对话")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="Message.created_at"
    )
    tasks: Mapped[list["Task"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="Task.created_at"
    )
    shares: Mapped[list["ConversationShare"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class ConversationShare(Base):
    """One-time rotatable share links: creating a new share invalidates previous ones."""

    __tablename__ = "conversation_shares"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    conversation: Mapped["Conversation"] = relationship(back_populates="shares")


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(String(36), ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text, default="")
    file_ids: Mapped[str] = mapped_column(Text, default="")  # comma-separated
    artifacts: Mapped[str] = mapped_column(Text, default="")  # JSON: [{name, size, url, object_key}]
    # 流式中断/异常截断的 AI 回复：落库展示用，组装 LLM 上下文时默认排除
    stopped: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")


class Task(Base):
    """会话中提取/手动添加的任务（任务提取面板 + 任务中心）。"""

    # 与公共 TaskRecord（表名 tasks）区分；见 docs/DATABASE.md
    __tablename__ = "assistant_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    text: Mapped[str] = mapped_column(String(255))
    team: Mapped[str] = mapped_column(String(64), default="待分配")
    owner: Mapped[str] = mapped_column(String(64), default="待分配")
    due: Mapped[str] = mapped_column(String(64), default="待定")
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    conversation: Mapped["Conversation"] = relationship(back_populates="tasks")


class UploadedFile(Base):
    __tablename__ = "uploaded_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    filename: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[str] = mapped_column(String(128), default="application/octet-stream")
    size: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), index=True, default="")  # sha256，内容级去重
    object_key: Mapped[str] = mapped_column(String(1024))
    bucket: Mapped[str] = mapped_column(String(128))
    summary: Mapped[str] = mapped_column(Text, default="")  # 文件理解摘要（JSON 字符串）
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GeneratedArtifact(Base):
    """generated/ 目录下 docx/pptx 产物归属登记。"""

    __tablename__ = "generated_artifacts"

    filename: Mapped[str] = mapped_column(String(256), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(36), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
