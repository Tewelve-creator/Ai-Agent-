from datetime import datetime, timezone

from app.schemas.calendar import CalendarEventCreate


def _dt(y: int, m: int, d: int, hh: int, mm: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


SEED_EVENTS: list[CalendarEventCreate] = [
    CalendarEventCreate(
        title="产品需求评审会",
        description="评审 Q2 产品需求与优先级",
        start_at=_dt(2025, 5, 20, 9, 0),
        end_at=_dt(2025, 5, 20, 10, 30),
        location="A301会议室",
        event_type="important",
        color="#22C55E",
        participants="产品组,研发组",
    ),
    CalendarEventCreate(
        title="客户演示会议",
        description="TechCorp AI 助手产品演示",
        start_at=_dt(2025, 5, 20, 14, 0),
        end_at=_dt(2025, 5, 20, 15, 30),
        location="线上会议室",
        event_type="team",
        color="#F59E0B",
        participants="张伟,管理员",
    ),
    CalendarEventCreate(
        title="周例会同步",
        description="本周进度同步",
        start_at=_dt(2025, 5, 20, 16, 0),
        end_at=_dt(2025, 5, 20, 17, 0),
        location="B201",
        event_type="my",
        color="#A855F7",
        participants="全员",
    ),
    CalendarEventCreate(
        title="技术方案评审",
        start_at=_dt(2025, 5, 21, 10, 0),
        end_at=_dt(2025, 5, 21, 11, 30),
        location="C会议室",
        event_type="team",
        color="#246BFE",
        participants="架构组",
    ),
    CalendarEventCreate(
        title="合同商务沟通",
        start_at=_dt(2025, 5, 22, 15, 0),
        end_at=_dt(2025, 5, 22, 16, 0),
        location="商务部",
        event_type="important",
        color="#F59E0B",
        participants="法务,商务",
    ),
    CalendarEventCreate(
        title="个人学习计划",
        start_at=_dt(2025, 5, 23, 19, 0),
        end_at=_dt(2025, 5, 23, 20, 30),
        location="线上",
        event_type="personal",
        color="#64748B",
        participants="管理员",
    ),
]
