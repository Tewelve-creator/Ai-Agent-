"""PPT Agent 任务历史（梁孟帅）。"""
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import PortableJSON


class PptJob(Base):
    __tablename__ = "ppt_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: f"ppt_{uuid4().hex[:12]}")
    title: Mapped[str] = mapped_column(String(300), default="")
    outline: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    bullets: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    file_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    # queued/running/success/failed
    error_message: Mapped[str] = mapped_column(Text, default="")
    extra: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
