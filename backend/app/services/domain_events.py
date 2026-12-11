"""进程内领域事件总线（本阶段不上 MQ）。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("app.domain_events")

Handler = Callable[["DomainEvent"], None]


@dataclass
class DomainEvent:
    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


_handlers: list[Handler] = []


def subscribe(handler: Handler) -> None:
    if handler not in _handlers:
        _handlers.append(handler)


def publish(event: DomainEvent) -> None:
    logger.info("domain_event name=%s payload_keys=%s", event.name, list(event.payload.keys()))
    for handler in list(_handlers):
        try:
            handler(event)
        except Exception:  # noqa: BLE001
            logger.exception("domain_event handler failed name=%s", event.name)


def publish_named(name: str, **payload: Any) -> DomainEvent:
    event = DomainEvent(name=name, payload=payload)
    publish(event)
    return event


# 预置事件名（与设计文档对齐）
ATTENDANCE_CHECKED_IN = "AttendanceCheckedIn"
ATTENDANCE_CHECKED_OUT = "AttendanceCheckedOut"
ATTENDANCE_REJECTED = "AttendanceRejected"
BIOMETRIC_ENROLLED = "BiometricEnrolled"
