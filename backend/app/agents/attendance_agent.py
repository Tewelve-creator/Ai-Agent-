"""Attendance Agent：经 Facade 的确定性查询/分析入口（供多 Agent 编排）。"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.common import TaskResult
from app.services.attendance_facade import AttendanceFacade


async def run_attendance_agent(
    db: AsyncSession,
    *,
    owner_id: str,
    role: str | None = None,
    action: str | None = None,
    question: str | None = None,
    month: str | None = None,
    day: str | None = None,
    scope: str | None = None,
) -> TaskResult:
    facade = AttendanceFacade(db, owner_id, role=role)
    payload = await facade.handle_agent_action(
        action=action,
        month=month,
        day=day,
        scope=scope,
        question=question,
    )
    return TaskResult(
        task_id=str(uuid4()),
        agent="attendance_agent",
        status="done",
        output=payload if isinstance(payload, dict) else {"data": payload},
        next_action="open_attendance",
    )


def attendance_agent_meta() -> dict[str, Any]:
    return {
        "id": "attendance_agent",
        "name": "考勤 Agent",
        "owner": "考勤组",
        "desc": "查询打卡、日汇总、迟到统计与补卡引导",
    }
