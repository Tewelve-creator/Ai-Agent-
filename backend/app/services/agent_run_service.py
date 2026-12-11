"""多 Agent run 持久化。"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow import AgentRun

logger = logging.getLogger("app.agent.run")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def save_agent_run(
    db: AsyncSession,
    *,
    task_id: str,
    owner_id: str,
    task: str,
    status: str,
    selected_agents: list[dict[str, Any]],
    logs: list[dict[str, Any]],
    result: dict[str, Any],
    planner_source: str = "rules",
) -> AgentRun:
    row = AgentRun(
        id=f"ar_{uuid4().hex[:12]}",
        task_id=task_id,
        owner_id=owner_id,
        task=task,
        status=status,
        selected_agents=selected_agents,
        logs=logs,
        result=result,
        planner_source=planner_source,
        started_at=_utcnow(),
        finished_at=_utcnow(),
    )
    db.add(row)
    await db.flush()
    logger.info(
        "agent run saved",
        extra={
            "task_id": task_id,
            "owner_id": owner_id,
            "agent_count": len(selected_agents),
            "planner_source": planner_source,
        },
    )
    return row


async def list_agent_runs(
    db: AsyncSession,
    *,
    owner_id: str,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.models.workflow import AgentRun

    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    offset = (page - 1) * page_size
    filters = (AgentRun.owner_id == owner_id,)

    total = await db.scalar(select(func.count()).select_from(AgentRun).where(*filters)) or 0
    rows = await db.scalars(
        select(AgentRun)
        .where(*filters)
        .order_by(AgentRun.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )

    items = []
    for run in rows.all():
        agents = run.selected_agents if isinstance(run.selected_agents, list) else []
        logs = run.logs if isinstance(run.logs, list) else []
        items.append(
            {
                "run_id": run.id,
                "task_id": run.task_id,
                "task": run.task,
                "status": run.status,
                "planner_source": run.planner_source,
                "agent_count": len(agents),
                "agent_names": [a.get("name") for a in agents if isinstance(a, dict) and a.get("name")],
                "log_count": len(logs),
                "created_at": run.created_at.isoformat() if run.created_at else None,
                "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            }
        )

    return {"items": items, "total": total, "page": page, "page_size": page_size}


async def get_agent_run_detail(
    db: AsyncSession,
    *,
    task_id: str,
    owner_id: str,
) -> AgentRun | None:
    from sqlalchemy import select

    from app.models.workflow import AgentRun

    result = await db.execute(
        select(AgentRun).where(AgentRun.task_id == task_id, AgentRun.owner_id == owner_id)
    )
    return result.scalar_one_or_none()
