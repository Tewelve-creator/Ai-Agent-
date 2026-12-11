"""浏览器 Agent 运行历史（周生栋）。"""
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import PortableJSON


class BrowserRun(Base):
    __tablename__ = "browser_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: f"br_{uuid4().hex[:12]}")
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(32), default="search", index=True)  # search/fetch/research
    query: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(1000), default="")
    status: Mapped[str] = mapped_column(String(32), default="success", index=True)
    result: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    owner_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
