"""AttendanceNotifyService：可插拔通知通道（一期 stub）。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

logger = logging.getLogger("app.attendance.notify")


class NotifyChannel(Protocol):
    name: str

    async def send(self, *, owner_id: str, title: str, body: str, meta: dict | None = None) -> None: ...


@dataclass
class ConsoleNotifyChannel:
    name: str = "console"

    async def send(self, *, owner_id: str, title: str, body: str, meta: dict | None = None) -> None:
        logger.info("[notify:%s] owner=%s title=%s body=%s meta=%s", self.name, owner_id, title, body, meta or {})


class AttendanceNotifyService:
    def __init__(self, channels: list[NotifyChannel] | None = None):
        self.channels = list(channels or [ConsoleNotifyChannel()])

    async def notify_missed_check_in(self, *, owner_id: str, work_day: str) -> None:
        title = "未签到提醒"
        body = f"{work_day} 尚未完成上班打卡，请尽快处理或提交补卡申请。"
        for ch in self.channels:
            await ch.send(owner_id=owner_id, title=title, body=body, meta={"work_day": work_day, "kind": "missed_check_in"})

    async def notify_makeup_reviewed(self, *, owner_id: str, approved: bool, work_day: str) -> None:
        title = "补卡审核结果"
        body = f"{work_day} 的补卡申请已{'通过' if approved else '驳回'}。"
        for ch in self.channels:
            await ch.send(
                owner_id=owner_id,
                title=title,
                body=body,
                meta={"work_day": work_day, "kind": "makeup_reviewed", "approved": approved},
            )

    async def tick_demo(self) -> dict:
        """演示调度点：记录一次 tick，不强制真推。"""
        now = datetime.now(timezone.utc).isoformat()
        logger.info("[notify] tick at %s channels=%s", now, [c.name for c in self.channels])
        return {"ticked_at": now, "channels": [c.name for c in self.channels]}
