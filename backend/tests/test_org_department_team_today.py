"""部门成员隔离 + 团队今日打卡名单（含未打卡合成）。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401 — register OrgDepartment etc.
from app.core.auth import owner_id_for_phone
from app.core.rbac import has_permission
from app.db.base import Base
from app.models.attendance import AttendanceSettings, AttendanceShift
from app.services.attendance_facade import AttendanceFacade
from app.services.attendance_rules import SHIFT_STANDARD_ID
from app.services.org_department_service import OrgDepartmentService


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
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
        yield db
    await engine.dispose()


@pytest.mark.asyncio
async def test_phone_unique_across_departments(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    a = await svc.create_department(name="A组", code="dept_a")
    b = await svc.create_department(name="B组", code="dept_b")
    await svc.replace_members(a["id"], [{"phone": "13800000001", "is_manager": False}])
    # 调到 B 组：全局一人一部门，旧归属应被移除
    await svc.replace_members(b["id"], [{"phone": "13800000001", "is_manager": True}])
    a_members = await svc.list_members(a["id"])
    b_members = await svc.list_members(b["id"])
    assert a_members == []
    assert len(b_members) == 1
    assert b_members[0]["is_manager"] is True


@pytest.mark.asyncio
async def test_duplicate_department_code(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    await svc.create_department(name="A", code="same_code")
    with pytest.raises(ValueError, match="duplicate_code"):
        await svc.create_department(name="B", code="same_code")


@pytest.mark.asyncio
async def test_team_today_isolates_departments_and_synthesizes_absent(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    dept_a = await svc.create_department(name="产品A", code="prod_a")
    dept_b = await svc.create_department(name="产品B", code="prod_b")

    mgr_a_phone = "13900000011"
    emp_a_phone = "13900000012"
    emp_b_phone = "13900000022"
    mgr_a = owner_id_for_phone(mgr_a_phone)
    emp_a = owner_id_for_phone(emp_a_phone)
    emp_b = owner_id_for_phone(emp_b_phone)

    await svc.replace_members(
        dept_a["id"],
        [
            {"phone": mgr_a_phone, "is_manager": True},
            {"phone": emp_a_phone, "is_manager": False},
        ],
    )
    await svc.replace_members(
        dept_b["id"],
        [{"phone": emp_b_phone, "is_manager": False}],
    )

    day = date.today().isoformat()
    facade = AttendanceFacade(db_session, mgr_a, role="dept_manager")
    payload = await facade.team_today(day=day)
    data = payload["data"]
    tails = {i.get("phone_tail") for i in data["items"]}

    assert "0022" not in tails  # 部门 B 员工不应出现
    assert "0011" in tails and "0012" in tails
    assert data["total"] == 2
    assert all(i["status"] == "absent" for i in data["items"])
    assert data["absent_count"] == 2
    assert data["department"]["code"] == "prod_a"
    # 经理视图脱敏：无原始 owner_id
    assert all("owner_id" not in i for i in data["items"])
    assert all(i.get("display_id") for i in data["items"])


@pytest.mark.asyncio
async def test_team_today_requires_is_manager_flag(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="产品", code="prod")
    phone = "13900000100"
    oid = owner_id_for_phone(phone)
    await svc.replace_members(dept["id"], [{"phone": phone, "is_manager": False}])
    facade = AttendanceFacade(db_session, oid, role="dept_manager")
    data = (await facade.team_today())["data"]
    assert data["items"] == []
    assert "部门经理" in (data.get("hint") or "")


@pytest.mark.asyncio
async def test_disabled_department_hides_roster(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="停用组", code="off")
    phone = "13900000101"
    oid = owner_id_for_phone(phone)
    await svc.replace_members(dept["id"], [{"phone": phone, "is_manager": True}])
    await svc.update_department(dept["id"], enabled=False)
    facade = AttendanceFacade(db_session, oid, role="dept_manager")
    data = (await facade.team_today())["data"]
    assert data["items"] == []
    assert "停用" in (data.get("hint") or "")


@pytest.mark.asyncio
async def test_team_today_invalid_and_future_day(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="日", code="day")
    phone = "13900000102"
    oid = owner_id_for_phone(phone)
    await svc.replace_members(dept["id"], [{"phone": phone, "is_manager": True}])
    facade = AttendanceFacade(db_session, oid, role="dept_manager")

    bad = await facade.team_today(day="not-a-date")
    assert bad["data"].get("status") == "error"
    assert bad["data"].get("code") == "invalid_date"

    future = (date.today() + timedelta(days=3)).isoformat()
    fut = await facade.team_today(day=future)
    assert fut["data"].get("status") == "error"
    assert fut["data"].get("code") == "date_in_future"

    old = (date.today() - timedelta(days=120)).isoformat()
    too_old = await facade.team_today(day=old)
    assert too_old["data"].get("status") == "error"
    assert too_old["data"].get("code") == "date_out_of_range"


@pytest.mark.asyncio
async def test_team_today_empty_without_membership(db_session) -> None:
    orphan = owner_id_for_phone("13900000999")
    facade = AttendanceFacade(db_session, orphan, role="dept_manager")
    payload = await facade.team_today()
    data = payload["data"]
    assert data["items"] == []
    assert data["total"] == 0
    assert data.get("hint")


@pytest.mark.asyncio
async def test_employee_cannot_team_today(db_session) -> None:
    assert not has_permission("employee", "attendance:team")
    facade = AttendanceFacade(db_session, owner_id_for_phone("13900000888"), role="employee")
    with pytest.raises(HTTPException) as ei:
        await facade.team_today()
    assert ei.value.status_code == 403


@pytest.mark.asyncio
async def test_dept_manager_monthly_report_no_403(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="研发", code="rd")
    phone = "13700000001"
    oid = owner_id_for_phone(phone)
    await svc.replace_members(dept["id"], [{"phone": phone, "is_manager": True}])
    facade = AttendanceFacade(db_session, oid, role="dept_manager")
    payload = await facade.get_report(month=date.today().strftime("%Y-%m"), scope="team")
    assert payload["data"].get("status") != "error"
    assert payload["scope"] == "TEAM"


@pytest.mark.asyncio
async def test_me_department_hides_members_for_non_manager(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="隐", code="hide")
    phone = "13900000200"
    oid = owner_id_for_phone(phone)
    await svc.replace_members(
        dept["id"],
        [
            {"phone": phone, "is_manager": False},
            {"phone": "13900000201", "is_manager": True},
        ],
    )
    data = await svc.me_department(oid, role="employee")
    assert data["members"] == []
    assert data.get("hint")


@pytest.mark.asyncio
async def test_team_today_redacts_owner_id_for_manager(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="脱敏", code="redact")
    phone = "13900000210"
    oid = owner_id_for_phone(phone)
    await svc.replace_members(dept["id"], [{"phone": phone, "is_manager": True}])
    facade = AttendanceFacade(db_session, oid, role="dept_manager")
    data = (await facade.team_today())["data"]
    assert data["items"]
    assert "owner_id" not in data["items"][0]
    assert data["items"][0].get("display_id")


@pytest.mark.asyncio
async def test_confirm_empty_required(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="空", code="empty")
    await svc.replace_members(dept["id"], [{"phone": "13900000220", "is_manager": False}])
    with pytest.raises(ValueError, match="confirm_empty_required"):
        await svc.replace_members(dept["id"], [])
    await svc.replace_members(dept["id"], [], confirm_empty=True)
    assert await svc.list_members(dept["id"]) == []


@pytest.mark.asyncio
async def test_hr_team_today_skips_disabled_dept_members(db_session) -> None:
    svc = OrgDepartmentService(db_session)
    on = await svc.create_department(name="在用", code="on")
    off = await svc.create_department(name="停用", code="off2")
    await svc.replace_members(on["id"], [{"phone": "13600000001", "is_manager": False}])
    await svc.replace_members(off["id"], [{"phone": "13600000002", "is_manager": False}])
    await svc.update_department(off["id"], enabled=False)

    hr = owner_id_for_phone("13600000999")
    facade = AttendanceFacade(db_session, hr, role="hr")
    data = (await facade.team_today())["data"]
    ids = {i["owner_id"] for i in data["items"]}
    assert owner_id_for_phone("13600000001") in ids
    assert owner_id_for_phone("13600000002") not in ids
