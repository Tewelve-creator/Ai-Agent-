"""公共表：文件元数据、统一任务（全组共用）。"""
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import DateTime, String, Text, BigInteger, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import PortableJSON


class FileObject(Base):
    """MinIO / 本地文件元数据（文件本体不进库）。"""

    __tablename__ = "files"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: uuid4().hex)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    object_name: Mapped[str] = mapped_column(String(500), default="")
    bucket: Mapped[str] = mapped_column(String(120), default="ai-agent-files")
    mime_type: Mapped[str] = mapped_column(String(120), default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    module: Mapped[str] = mapped_column(String(64), default="", index=True)  # excel/rag/ppt/email/assistant
    status: Mapped[str] = mapped_column(String(32), default="ready")  # ready/deleted
    stored: Mapped[str] = mapped_column(String(32), default="local")  # local/minio
    extra: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskRecord(Base):
    """统一 Agent / 长任务记录，对齐 TaskResult 协议。

    表名用 task_records，避免与助手模块会话任务表 tasks（assistant.Task）冲突。
    """

    __tablename__ = "task_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: f"task_{uuid4().hex[:10]}")
    owner_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    agent: Mapped[str] = mapped_column(String(64), default="", index=True)
    module: Mapped[str] = mapped_column(String(64), default="", index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    # queued / running / waiting / success / failed
    input: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    output: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    artifacts: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    next_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    parent_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
