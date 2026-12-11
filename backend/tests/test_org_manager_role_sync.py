"""部门经理勾选 ↔ 角色锁定联动。"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.rbac import ROLE_ADMIN, ROLE_DEPT_MANAGER, ROLE_EMPLOYEE, ROLE_HR
from app.db.base import Base
from app.services import rbac_assignment
from app.services.org_department_service import OrgDepartmentService


@pytest.fixture
def rbac_file(tmp_path, monkeypatch):
    path = tmp_path / "rbac_assignments.json"
    monkeypatch.setattr(rbac_assignment, "_FILE", path)
    return path


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        yield db
    await engine.dispose()


def test_apply_org_manager_lock_atomic_skips_higher_role(rbac_file) -> None:
    rbac_assignment.set_assigned_role("13800000001", ROLE_ADMIN, source=rbac_assignment.SOURCE_MANUAL)
    result = rbac_assignment.apply_org_manager_lock("13800000001", assigned_by="actor")
    assert result["skipped"] is True
    assert result["skip_code"] == "higher_role"
    assert rbac_assignment.get_assigned_role("13800000001") == ROLE_ADMIN


def test_apply_org_manager_lock_upgrades_employee(rbac_file) -> None:
    rbac_assignment.set_assigned_role("13800000002", ROLE_EMPLOYEE)
    result = rbac_assignment.apply_org_manager_lock("13800000002")
    assert result["applied"] is True
    assert rbac_assignment.get_assigned_role("13800000002") == ROLE_DEPT_MANAGER
    assert rbac_assignment.get_assignment_source("13800000002") == rbac_assignment.SOURCE_ORG_MANAGER


def test_release_org_manager_lock_preserves_manual(rbac_file) -> None:
    rbac_assignment.set_assigned_role(
        "13800000003", ROLE_DEPT_MANAGER, source=rbac_assignment.SOURCE_MANUAL
    )
    result = rbac_assignment.release_org_manager_lock("13800000003")
    assert result["skipped"] is True
    assert result["skip_code"] == "manual_lock"
    assert rbac_assignment.get_assigned_role("13800000003") == ROLE_DEPT_MANAGER


def test_release_org_manager_lock_clears_org_source(rbac_file) -> None:
    rbac_assignment.apply_org_manager_lock("13800000004")
    result = rbac_assignment.release_org_manager_lock("13800000004")
    assert result["applied"] is True
    assert rbac_assignment.get_assigned_role("13800000004") is None


@pytest.mark.asyncio
async def test_replace_members_syncs_manager_role(db_session, rbac_file) -> None:
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="研发", code="rd_sync")
    out = await svc.replace_members(
        dept["id"],
        [{"phone": "13900000011", "is_manager": True}],
        actor_owner_id="admin-1",
    )
    assert out["role_sync_applied"] >= 1
    assert rbac_assignment.get_assigned_role("13900000011") == ROLE_DEPT_MANAGER
    assert not out["role_sync_warnings"]

    out2 = await svc.replace_members(
        dept["id"],
        [{"phone": "13900000011", "is_manager": False}],
        actor_owner_id="admin-1",
    )
    assert rbac_assignment.get_assigned_role("13900000011") is None
    assert out2["role_sync_applied"] >= 1


@pytest.mark.asyncio
async def test_replace_members_does_not_override_hr(db_session, rbac_file) -> None:
    rbac_assignment.set_assigned_role("13900000012", ROLE_HR, source=rbac_assignment.SOURCE_MANUAL)
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="人事部", code="hr_sync")
    out = await svc.replace_members(
        dept["id"],
        [{"phone": "13900000012", "is_manager": True}],
    )
    assert rbac_assignment.get_assigned_role("13900000012") == ROLE_HR
    assert any(w["code"] == "higher_role" for w in out["role_sync_warnings"])


@pytest.mark.asyncio
async def test_replace_members_keeps_manual_dept_manager(db_session, rbac_file) -> None:
    rbac_assignment.set_assigned_role(
        "13900000013", ROLE_DEPT_MANAGER, source=rbac_assignment.SOURCE_MANUAL
    )
    svc = OrgDepartmentService(db_session)
    dept = await svc.create_department(name="产品", code="pm_sync")
    out = await svc.replace_members(
        dept["id"],
        [{"phone": "13900000013", "is_manager": False}],
    )
    assert rbac_assignment.get_assigned_role("13900000013") == ROLE_DEPT_MANAGER
    assert any(w["code"] == "manual_lock" for w in out["role_sync_warnings"])
