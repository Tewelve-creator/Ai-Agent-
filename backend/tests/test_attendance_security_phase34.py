"""Security: ticket-bound role, spoof X-Demo-Role ignored, self-review policy."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.auth import get_demo_role
from app.core.owner_ticket import issue_owner_ticket, role_from_ticket, verify_owner_ticket
from app.core.rbac import ROLE_EMPLOYEE, has_permission
from app.db.base import Base
from app.models.attendance import AttendanceSettings, AttendanceShift
from app.services.attendance_facade import AttendanceFacade
from app.services.attendance_makeup_service import AttendanceMakeupService
from app.services.attendance_rules import SHIFT_STANDARD_ID
from app.services.attendance_scope import require_cross_owner_data, resolve_scope
from app.services import auth_service
from app.services import rbac_assignment
from fastapi import HTTPException


def test_ticket_binds_role_and_ignores_header_spoof() -> None:
    owner = "11111111-1111-4111-8111-111111111111"
    ticket, _ = issue_owner_ticket(owner, "employee")
    assert verify_owner_ticket(owner, ticket)
    assert role_from_ticket(owner, ticket) == "employee"
    # 票内是 employee，即使调用方想当 admin，role_from_ticket 仍是 employee
    assert not has_permission(role_from_ticket(owner, ticket), "attendance:admin")

    admin_ticket, _ = issue_owner_ticket(owner, "admin")
    assert role_from_ticket(owner, admin_ticket) == "admin"
    assert has_permission(role_from_ticket(owner, admin_ticket), "attendance:admin")


def test_dependency_uses_ticket_role_not_client_header() -> None:
    owner = "11111111-1111-4111-8111-111111111111"
    ticket, _ = issue_owner_ticket(owner, "employee")
    assert get_demo_role("admin", ticket, owner) == ROLE_EMPLOYEE


def test_production_login_cannot_self_select_privileged_role(monkeypatch) -> None:
    monkeypatch.setattr(
        auth_service,
        "get_settings",
        lambda: SimpleNamespace(app_env="production", allow_self_select_roles=True),
    )
    monkeypatch.setattr(rbac_assignment, "get_assigned_role", lambda _phone: None)
    monkeypatch.setattr(rbac_assignment, "record_login", lambda *_args: None)

    result = auth_service._issue_login("13900000999", role="admin")

    assert result.role == ROLE_EMPLOYEE
    assert not has_permission(result.role, "attendance:admin")


def test_refresh_preserves_role_claim() -> None:
    owner = "22222222-2222-4222-8222-222222222222"
    ticket, _ = issue_owner_ticket(owner, "hr")
    role = role_from_ticket(owner, ticket)
    assert role == "hr"
    renewed, _ = issue_owner_ticket(owner, role)
    assert role_from_ticket(owner, renewed) == "hr"


def test_team_data_requires_review() -> None:
    resolve_scope("dept_manager", "team")  # team OK
    with pytest.raises(HTTPException) as ei:
        require_cross_owner_data("dept_manager")
    assert ei.value.status_code == 403
    require_cross_owner_data("hr")  # has review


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
async def test_admin_can_self_review_makeup() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner = "33333333-3333-4333-8333-333333333333"
    work_day = (date.today() - timedelta(days=1)).isoformat()

    async with sessions() as db:
        await _seed(db)
        created = await AttendanceMakeupService(db, owner).create(
            work_day=work_day, punch_type="in", reason="忘记打卡"
        )
        facade = AttendanceFacade(db, owner, role="admin")
        payload = await facade.review_makeup(request_id=created["id"], approve=True)
        data = payload.get("data") or {}
        assert data.get("status") == "approved"
        assert data.get("applied") is True


@pytest.mark.asyncio
async def test_hr_cannot_self_review_makeup() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner = "44444444-4444-4444-8444-444444444444"
    work_day = (date.today() - timedelta(days=1)).isoformat()

    async with sessions() as db:
        await _seed(db)
        created = await AttendanceMakeupService(db, owner).create(
            work_day=work_day, punch_type="in", reason="忘记打卡"
        )
        facade = AttendanceFacade(db, owner, role="hr")
        payload = await facade.review_makeup(request_id=created["id"], approve=True)
        data = payload.get("data") or {}
        assert data.get("status") == "error"
        assert data.get("code") == "self_review_denied"


@pytest.mark.asyncio
async def test_admin_can_delete_own_makeup() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner = "55555555-5555-4555-8555-555555555555"
    other = "66666666-6666-4666-8666-666666666666"
    work_day = (date.today() - timedelta(days=1)).isoformat()

    async with sessions() as db:
        await _seed(db)
        mine = await AttendanceMakeupService(db, owner).create(
            work_day=work_day, punch_type="in", reason="忘记打卡"
        )
        theirs = await AttendanceMakeupService(db, other).create(
            work_day=work_day, punch_type="in", reason="忘记打卡"
        )
        facade = AttendanceFacade(db, owner, role="admin")
        ok = await facade.delete_makeup(request_id=mine["id"])
        assert (ok.get("data") or {}).get("deleted") is True

        with pytest.raises(HTTPException) as ei:
            await facade.delete_makeup(request_id=theirs["id"])
        assert ei.value.status_code == 404

        # 非管理员不可删
        emp = AttendanceFacade(db, owner, role="employee")
        with pytest.raises(HTTPException) as e2:
            # employee 已无自己的单（刚删），再造一张后删应 403
            again = await AttendanceMakeupService(db, owner).create(
                work_day=(date.today() - timedelta(days=2)).isoformat(),
                punch_type="out",
                reason="测试删除权限",
            )
            await emp.delete_makeup(request_id=again["id"])
        assert e2.value.status_code == 403
