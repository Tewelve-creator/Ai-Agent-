"""按人默认班次：当前列表去重、清除恢复标准班、非法参数。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.base import Base
from app.models.attendance import AttendanceSettings, AttendanceShift
from app.services.attendance_calculator import AttendanceCalculator
from app.services.attendance_rules import SHIFT_EARLY_ID, SHIFT_LATE_ID, SHIFT_STANDARD_ID


async def _seed(db) -> None:
    db.add(
        AttendanceSettings(
            id="00000000-0000-4000-8000-000000000010",
            name="默认",
            timezone="Asia/Shanghai",
            workdays=[1, 2, 3, 4, 5],
            enabled=True,
        )
    )
    for sid, code, name, start, end in (
        (SHIFT_STANDARD_ID, "standard", "标准班", "09:00", "18:00"),
        (SHIFT_EARLY_ID, "early", "早班", "08:00", "17:00"),
        (SHIFT_LATE_ID, "late", "晚班", "10:00", "19:00"),
    ):
        db.add(
            AttendanceShift(
                id=sid,
                code=code,
                name=name,
                work_start=start,
                work_end=end,
                late_grace_minutes=0,
                early_leave_grace_minutes=0,
                punch_in_window_start="06:00",
                punch_in_window_end="12:00",
                punch_out_window_start="16:00",
                punch_out_window_end="23:59",
                enabled=True,
            )
        )
    await db.commit()


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        await _seed(db)
        yield db
    await engine.dispose()


@pytest.mark.asyncio
async def test_list_current_dedupes_per_owner(db_session) -> None:
    calc = AttendanceCalculator(db_session)
    owner = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    today = date.today()
    past = (today - timedelta(days=10)).isoformat()
    older = (today - timedelta(days=30)).isoformat()
    await calc.set_user_default_shift(owner_id=owner, shift_id=SHIFT_EARLY_ID, effective_from=older)
    await calc.set_user_default_shift(owner_id=owner, shift_id=SHIFT_LATE_ID, effective_from=past)
    await db_session.commit()

    current = await calc.list_user_default_shifts(mode="current", as_of=today.isoformat())
    assert len(current) == 1
    assert current[0]["owner_id"] == owner
    assert current[0]["shift_id"] == SHIFT_LATE_ID
    assert current[0]["is_current"] is True

    history = await calc.list_user_default_shifts(mode="history", as_of=today.isoformat())
    assert len(history) == 2


@pytest.mark.asyncio
async def test_list_shows_future_as_pending(db_session) -> None:
    calc = AttendanceCalculator(db_session)
    owner = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    today = date.today()
    future = (today + timedelta(days=7)).isoformat()
    await calc.set_user_default_shift(owner_id=owner, shift_id=SHIFT_EARLY_ID, effective_from=future)
    await db_session.commit()

    rows = await calc.list_user_default_shifts(mode="current", as_of=today.isoformat())
    assert len(rows) == 1
    assert rows[0]["is_current"] is False
    assert rows[0]["shift_id"] == SHIFT_EARLY_ID

    resolved = await calc.resolve_shift(owner, today.isoformat())
    assert resolved.id == SHIFT_STANDARD_ID


@pytest.mark.asyncio
async def test_clear_restores_standard(db_session) -> None:
    calc = AttendanceCalculator(db_session)
    owner = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
    today = date.today().isoformat()
    await calc.set_user_default_shift(owner_id=owner, shift_id=SHIFT_EARLY_ID, effective_from=today)
    await calc.set_user_default_shift(
        owner_id=owner,
        shift_id=SHIFT_LATE_ID,
        effective_from=(date.today() + timedelta(days=3)).isoformat(),
    )
    await db_session.commit()

    assert (await calc.resolve_shift(owner, today)).id == SHIFT_EARLY_ID
    cleared = await calc.clear_user_default_shifts(owner_id=owner)
    await db_session.commit()
    assert cleared["deleted"] == 2
    assert (await calc.resolve_shift(owner, today)).id == SHIFT_STANDARD_ID
    assert await calc.list_user_default_shifts(mode="current") == []


@pytest.mark.asyncio
async def test_invalid_shift_and_date(db_session) -> None:
    calc = AttendanceCalculator(db_session)
    owner = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
    with pytest.raises(ValueError, match="invalid_shift"):
        await calc.set_user_default_shift(owner_id=owner, shift_id="missing-shift")
    with pytest.raises(ValueError, match="invalid_date"):
        await calc.set_user_default_shift(
            owner_id=owner, shift_id=SHIFT_EARLY_ID, effective_from="not-a-date"
        )
    with pytest.raises(ValueError, match="invalid_list_mode"):
        await calc.list_user_default_shifts(mode="bogus")


@pytest.mark.asyncio
async def test_same_day_update_overwrites(db_session) -> None:
    calc = AttendanceCalculator(db_session)
    owner = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
    today = date.today().isoformat()
    await calc.set_user_default_shift(owner_id=owner, shift_id=SHIFT_EARLY_ID, effective_from=today)
    await calc.set_user_default_shift(owner_id=owner, shift_id=SHIFT_LATE_ID, effective_from=today)
    await db_session.commit()
    rows = await calc.list_user_default_shifts(mode="history")
    assert len(rows) == 1
    assert rows[0]["shift_id"] == SHIFT_LATE_ID
    assert (await calc.resolve_shift(owner, today)).id == SHIFT_LATE_ID
