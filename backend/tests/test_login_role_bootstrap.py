"""登录角色：默认员工、种子管理员、管理员分配优先。"""

from __future__ import annotations

from types import SimpleNamespace

from app.core.rbac import ROLE_ADMIN, ROLE_EMPLOYEE, ROLE_HR, has_permission
from app.services import auth_service, rbac_assignment


def test_new_phone_defaults_to_employee(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(rbac_assignment, "_FILE", tmp_path / "rbac_assignments.json")
    monkeypatch.setattr(
        auth_service,
        "get_settings",
        lambda: SimpleNamespace(app_env="production", allow_self_select_roles=False),
    )
    result = auth_service._issue_login("13900001111", role="admin")
    assert result.role == ROLE_EMPLOYEE
    assert result.role_locked is False
    assert result.role_source == "default"
    assert not has_permission(result.role, "admin:roles")


def test_bootstrap_phone_becomes_admin_once(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(rbac_assignment, "_FILE", tmp_path / "rbac_assignments.json")
    phone = "13199505867"
    first = auth_service._issue_login(phone, role="employee")
    assert first.role == ROLE_ADMIN
    assert first.role_locked is True
    assert has_permission(first.role, "admin:roles")
    assert rbac_assignment.get_assigned_role(phone) == ROLE_ADMIN

    # 管理员改派后，后续登录以分配为准
    rbac_assignment.set_assigned_role(phone, ROLE_HR, assigned_by="test")
    second = auth_service._issue_login(phone, role="admin")
    assert second.role == ROLE_HR
    assert second.role_locked is True


def test_assigned_role_overrides_client_role(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(rbac_assignment, "_FILE", tmp_path / "rbac_assignments.json")
    phone = "13800002222"
    rbac_assignment.set_assigned_role(phone, ROLE_HR, assigned_by="admin")
    result = auth_service._issue_login(phone, role="employee")
    assert result.role == ROLE_HR
    assert result.role_locked is True
    assert result.role_source == "assigned"
