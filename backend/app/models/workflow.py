"""工作流 / 多 Agent（徐宏卓）。"""
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import PortableJSON


class Workflow(Base):
    __tablename__ = "workflows"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: f"wf_{uuid4().hex[:12]}")
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    nodes: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    edges: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="draft")  # draft/published
    extra: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    runs: Mapped[list["WorkflowRun"]] = relationship(
        back_populates="workflow", cascade="all, delete-orphan"
    )


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: f"wfr_{uuid4().hex[:12]}")
    workflow_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workflows.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    context: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    logs: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    nodes: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    edges: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    paused_node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    result_snapshot: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    workflow: Mapped["Workflow"] = relationship(back_populates="runs")


class AgentRun(Base):
    """多 Agent 协同执行记录。"""

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: f"ar_{uuid4().hex[:12]}")
    task_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    owner_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    task: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="success", index=True)
    selected_agents: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    logs: Mapped[list[Any]] = mapped_column(PortableJSON, default=list)
    result: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    planner_source: Mapped[str] = mapped_column(String(32), default="rules")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskDispatch(Base):
    """站内任务派发总线：派发、接收、办理、验收与办结。"""

    __tablename__ = "task_dispatches"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: f"td_{uuid4().hex[:12]}")
    dispatcher_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    dispatcher_label: Mapped[str] = mapped_column(String(120), default="")
    assignee_label: Mapped[str] = mapped_column(String(120), default="")
    assignee_owner_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    # dispatched | claimed | in_progress | in_review | returned | done | cancelled | expired
    status: Mapped[str] = mapped_column(String(32), default="dispatched", index=True)
    priority: Mapped[str] = mapped_column(String(16), default="normal")  # low/normal/high
    email_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    workflow_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    workflow_run_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notify_email_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    extra: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
