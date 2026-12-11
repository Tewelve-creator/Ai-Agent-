"""Security: ticket version revocation + unbound role demotion."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.auth import get_demo_role, owner_id_for_phone
from app.core.owner_ticket import issue_owner_ticket, role_from_ticket, verify_owner_ticket
from app.core.rbac import ROLE_ADMIN, ROLE_EMPLOYEE, has_permission
from app.main import app
from app.services import rbac_assignment


@pytest.fixture
def rbac_file(tmp_path, monkeypatch):
    path = tmp_path / "rbac_assignments.json"
    monkeypatch.setattr(rbac_assignment, "_FILE", path)
    return path


def test_unbind_does_not_keep_ticket_privilege(rbac_file) -> None:
    phone = "13900001234"
    oid = owner_id_for_phone(phone)
    rbac_assignment.set_assigned_role(phone, ROLE_ADMIN, assigned_by="test")
    ticket, _ = issue_owner_ticket(oid, ROLE_ADMIN)
    assert get_demo_role("employee", ticket, oid) == ROLE_ADMIN

    rbac_assignment.set_assigned_role(phone, None, assigned_by="test")
    # 旧票因 version bump 失效
    assert verify_owner_ticket(oid, ticket) is False
    # 即便签发“声称 admin”的新票，无绑定也不得提权
    new_ticket, _ = issue_owner_ticket(oid, ROLE_ADMIN)
    assert get_demo_role("admin", new_ticket, oid) == ROLE_EMPLOYEE
    assert not has_permission(get_demo_role("admin", new_ticket, oid), "admin:roles")


def test_role_change_invalidates_old_ticket(rbac_file) -> None:
    phone = "13900001235"
    oid = owner_id_for_phone(phone)
    rbac_assignment.set_assigned_role(phone, "employee", assigned_by="test")
    ticket, _ = issue_owner_ticket(oid, "employee")
    assert verify_owner_ticket(oid, ticket)

    rbac_assignment.set_assigned_role(phone, "dept_manager", assigned_by="test")
    assert verify_owner_ticket(oid, ticket) is False
    assert role_from_ticket(oid, ticket) is None


def test_refresh_rejects_revoked_ticket(rbac_file) -> None:
    phone = "13900001236"
    oid = owner_id_for_phone(phone)
    rbac_assignment.set_assigned_role(phone, "hr", assigned_by="test")
    ticket, _ = issue_owner_ticket(oid, "hr")

    rbac_assignment.set_assigned_role(phone, None, assigned_by="test")
    assert verify_owner_ticket(oid, ticket) is False

    c = TestClient(app)
    r = c.post("/api/v1/auth/refresh", json={"owner_id": oid, "ticket": ticket})
    assert r.status_code == 401
