"""Phase3/4 makeup: punch time on work_day, review lock, agent guide, RBAC."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.base import Base
from app.models.attendance import AttendanceSettings, AttendanceShift
from app.services.attendance_facade import AttendanceFacade
from app.services.attendance_makeup_service import AttendanceMakeupService
from app.services.attendance_rules import SHIFT_STANDARD_ID, to_local
from app.services.attendance_scope import require_cross_owner_review, resolve_scope


async def _seed_shift_and_settings(db) -> None:
    db.add(
        AttendanceSettings(
            id="00000000-0000-4000-8000-000000000010",
            name="默认考勤规则",
            timezone="Asia/Shanghai",
            workdays=[1, 2, 3, 4, 5],
            work_start="09:00",
            work_end="18:00",
            enabled=True,
        )
    )
    db.add(
        AttendanceShift(
            id=SHIFT_STANDARD_ID,
            code="standard",
            name="标准班",
            work_start="09:00",
            work_end="18:00",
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


@pytest.mark.asyncio
async def test_makeup_requested_at_uses_work_day_shift_time() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    owner = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    work_day = (date.today() - timedelta(days=2)).isoformat()

    async with sessions() as db:
        await _seed_shift_and_settings(db)
        svc = AttendanceMakeupService(db, owner)
        row = await svc.create(work_day=work_day, punch_type="in", reason="忘记打卡了")
        assert row["status"] == "pending"
        punched = datetime.fromisoformat(row["requested_at"])
        local = to_local(punched, "Asia/Shanghai")
        assert local.date().isoformat() == work_day
        assert local.hour == 9 and local.minute == 0


@pytest.mark.asyncio
async def test_makeup_reject_empty_reason_and_future_date() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

    async with sessions() as db:
        await _seed_shift_and_settings(db)
        svc = AttendanceMakeupService(db, owner)
        with pytest.raises(ValueError, match="reason_required"):
            await svc.create(work_day=date.today().isoformat(), punch_type="in", reason=" ")
        future = (date.today() + timedelta(days=3)).isoformat()
        with pytest.raises(ValueError, match="date_out_of_range"):
            await svc.create(work_day=future, punch_type="in", reason="出差补卡")


@pytest.mark.asyncio
async def test_makeup_self_review_denied_and_second_review_conflict() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
    reviewer = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
    work_day = (date.today() - timedelta(days=1)).isoformat()

    async with sessions() as db:
        await _seed_shift_and_settings(db)
        svc = AttendanceMakeupService(db, owner)
        created = await svc.create(work_day=work_day, punch_type="out", reason="下班忘记")
        mid = created["id"]

        with pytest.raises(ValueError, match="self_review_denied"):
            await svc.review(request_id=mid, reviewer_id=owner, approve=True)

        out = await svc.review(request_id=mid, reviewer_id=reviewer, approve=True)
        assert out["status"] == "approved"
        assert out.get("applied") is True
        punched = datetime.fromisoformat(out["requested_at"])
        local = to_local(punched, "Asia/Shanghai")
        assert local.date().isoformat() == work_day
        assert local.hour == 18

        with pytest.raises(ValueError, match="already_reviewed"):
            await svc.review(request_id=mid, reviewer_id=reviewer, approve=False)

        # 同日同类型已通过后禁止再申请
        with pytest.raises(ValueError, match="duplicate_approved|already_punched"):
            await svc.create(work_day=work_day, punch_type="out", reason="再次补下班")


@pytest.mark.asyncio
async def test_makeup_blocks_duplicate_pending_same_type() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner = "ffffffff-ffff-4fff-8fff-ffffffffffff"
    work_day = date.today().isoformat()

    async with sessions() as db:
        await _seed_shift_and_settings(db)
        svc = AttendanceMakeupService(db, owner)
        await svc.create(work_day=work_day, punch_type="in", reason="忘记上班")
        with pytest.raises(ValueError, match="duplicate_pending"):
            await svc.create(work_day=work_day, punch_type="in", reason="再补一次上班")
        # 不同类型仍可申请
        second = await svc.create(work_day=work_day, punch_type="out", reason="忘记下班")
        assert second["punch_type"] == "out"


@pytest.mark.asyncio
async def test_agent_guides_makeup_without_creating() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"

    async with sessions() as db:
        await _seed_shift_and_settings(db)
        facade = AttendanceFacade(db, owner, role="employee")
        guided = await facade.handle_agent_action(question="我昨天忘记打卡了，想申请补卡")
        assert guided["action"] == "makeup_guide"
        assert guided["data"].get("status") == "guide"

        listed = await AttendanceMakeupService(db, owner).list()
        assert listed == []

        confirmed = await facade.handle_agent_action(
            action="makeup_confirm",
            day=(date.today() - timedelta(days=1)).isoformat(),
            punch_type="in",
            reason="昨天忘记打卡",
            confirm=True,
        )
        assert confirmed["action"] == "makeup"
        assert confirmed["data"].get("status") == "pending"

        # makeup_create 不得旁路建单
        blocked = await facade.handle_agent_action(
            action="makeup_create",
            day=(date.today() - timedelta(days=2)).isoformat(),
            reason="旁路",
            confirm=True,
        )
        assert blocked["action"] == "makeup_guide"


def test_resolve_scope_and_review_gate() -> None:
    assert resolve_scope("employee", "self").value == "SELF"
    with pytest.raises(Exception):
        resolve_scope("employee", "team")
    assert resolve_scope("hr", "team").value == "TEAM"
    require_cross_owner_review("hr")
    with pytest.raises(Exception):
        require_cross_owner_review("dept_manager")
