"""体验模式角色分配：管理员可为手机号指定角色（持久化到 storage）。"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from app.core.rbac import (
    ROLE_DEFS,
    ROLE_DEPT_MANAGER,
    ROLE_EMPLOYEE,
    normalize_role,
    role_label,
)

logger = logging.getLogger("app.services.rbac_assignment")

_STORAGE = Path(__file__).resolve().parents[2] / "storage"
_FILE = _STORAGE / "rbac_assignments.json"
_LOCK = threading.Lock()

SOURCE_MANUAL = "manual"
SOURCE_ORG_MANAGER = "org_manager"
SOURCE_BOOTSTRAP = "bootstrap"
_ORG_UPGRADE_ALLOW = frozenset({ROLE_EMPLOYEE, ROLE_DEPT_MANAGER})

# 首次登录且尚无角色分配时，自动锁定为管理员（之后仍可由管理员改派）
BOOTSTRAP_ADMIN_PHONES = frozenset({"13199505867"})


def _empty() -> dict[str, Any]:
    return {
        "assignments": {},
        "assignment_sources": {},
        "logins": {},
        "ticket_versions": {},
    }


def _load() -> dict[str, Any]:
    if not _FILE.exists():
        return _empty()
    try:
        raw = json.loads(_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return _empty()
        raw.setdefault("assignments", {})
        raw.setdefault("assignment_sources", {})
        raw.setdefault("logins", {})
        raw.setdefault("ticket_versions", {})
        return raw
    except Exception:  # noqa: BLE001
        return _empty()


def _save(data: dict[str, Any]) -> None:
    _STORAGE.mkdir(parents=True, exist_ok=True)
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_FILE)


def get_ticket_version(owner_id: str) -> int:
    """当前 owner 票据版本；未记录视为 0（兼容旧票）。"""
    oid = (owner_id or "").strip()
    if not oid:
        return 0
    with _LOCK:
        data = _load()
        versions = data.get("ticket_versions") or {}
        try:
            return max(0, int(versions.get(oid) or 0))
        except (TypeError, ValueError):
            return 0


def bump_ticket_version_for_phone(phone: str) -> int:
    """角色绑定变更时递增版本，使该手机号对应 owner 的旧票立即失效。"""
    from app.core.auth import owner_id_for_phone

    digits = (phone or "").strip()
    if not digits:
        return 0
    oid = owner_id_for_phone(digits)
    with _LOCK:
        data = _load()
        versions: dict = data.setdefault("ticket_versions", {})
        try:
            cur = max(0, int(versions.get(oid) or 0))
        except (TypeError, ValueError):
            cur = 0
        nxt = cur + 1
        versions[oid] = nxt
        data["updated_at"] = int(time.time())
        _save(data)
    return nxt


def _norm_phone(phone: str) -> str:
    digits = (phone or "").strip()
    if not digits or len(digits) != 11 or not digits.isdigit() or not digits.startswith("1"):
        raise ValueError("手机号格式不正确")
    return digits


def _assignment_role(raw: Any) -> str | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, dict):
        role = raw.get("role")
        return normalize_role(str(role)) if role else None
    return normalize_role(str(raw))


def get_assigned_role(phone: str) -> str | None:
    digits = (phone or "").strip()
    if not digits:
        return None
    with _LOCK:
        data = _load()
        role = (data.get("assignments") or {}).get(digits)
    return _assignment_role(role)


def ensure_bootstrap_admin(phone: str) -> str | None:
    """指定手机号首次无分配时种子为管理员并持久化；已有分配则不改动。

    返回应使用的角色码；非种子号或无需处理时返回 None。
    """
    from app.core.rbac import ROLE_ADMIN

    digits = (phone or "").strip()
    if digits not in BOOTSTRAP_ADMIN_PHONES:
        return None
    existing = get_assigned_role(digits)
    if existing:
        return existing
    result = set_assigned_role(
        digits,
        ROLE_ADMIN,
        assigned_by="system_bootstrap",
        source=SOURCE_BOOTSTRAP,
    )
    return result.get("role") or ROLE_ADMIN


def get_assignment_source(phone: str) -> str | None:
    digits = (phone or "").strip()
    if not digits:
        return None
    with _LOCK:
        data = _load()
        src = (data.get("assignment_sources") or {}).get(digits)
    if not src:
        return None
    return str(src)


def set_assigned_role(
    phone: str,
    role: str | None,
    *,
    assigned_by: str = "",
    source: str = SOURCE_MANUAL,
) -> dict[str, Any]:
    """手动分配/解锁角色。默认 source=manual，部门联动勿用此接口覆盖高权限。"""
    digits = _norm_phone(phone)
    src = (source or SOURCE_MANUAL).strip() or SOURCE_MANUAL
    with _LOCK:
        data = _load()
        assignments: dict = data.setdefault("assignments", {})
        sources: dict = data.setdefault("assignment_sources", {})
        before = _assignment_role(assignments.get(digits))
        if role is None or str(role).strip() == "":
            assignments.pop(digits, None)
            sources.pop(digits, None)
            logins: dict = data.setdefault("logins", {})
            if digits in logins and isinstance(logins[digits], dict):
                logins[digits]["role"] = normalize_role(None)
            locked = False
            role_code = None
        else:
            role_code = normalize_role(role)
            assignments[digits] = role_code
            sources[digits] = src
            locked = True
        data["updated_at"] = int(time.time())
        if assigned_by:
            data["updated_by"] = assigned_by
        _save(data)
    bump_ticket_version_for_phone(digits)
    _audit_assign(digits, assigned_by, before, role_code, src)
    return {
        "phone": digits,
        "role": role_code,
        "role_label": role_label(role_code) if role_code else None,
        "role_locked": locked,
        "source": src if locked else None,
        "applied": True,
        "skipped": False,
    }


def apply_org_manager_lock(phone: str, *, assigned_by: str = "") -> dict[str, Any]:
    """部门勾选经理：在同一把锁内条件写入 dept_manager，不覆盖 HR/财务/管理员。"""
    digits = _norm_phone(phone)
    with _LOCK:
        data = _load()
        assignments: dict = data.setdefault("assignments", {})
        sources: dict = data.setdefault("assignment_sources", {})
        before = _assignment_role(assignments.get(digits))
        if before is not None and before not in _ORG_UPGRADE_ALLOW:
            return {
                "phone": digits,
                "role": before,
                "role_label": role_label(before),
                "role_locked": True,
                "source": sources.get(digits) or SOURCE_MANUAL,
                "applied": False,
                "skipped": True,
                "skip_code": "higher_role",
                "message": f"已锁定为「{role_label(before)}」，未覆盖为部门经理",
            }
        role_code = ROLE_DEPT_MANAGER
        assignments[digits] = role_code
        sources[digits] = SOURCE_ORG_MANAGER
        data["updated_at"] = int(time.time())
        if assigned_by:
            data["updated_by"] = assigned_by
        _save(data)
    bump_ticket_version_for_phone(digits)
    _audit_assign(digits, assigned_by, before, role_code, SOURCE_ORG_MANAGER)
    return {
        "phone": digits,
        "role": role_code,
        "role_label": role_label(role_code),
        "role_locked": True,
        "source": SOURCE_ORG_MANAGER,
        "applied": True,
        "skipped": False,
    }


def release_org_manager_lock(phone: str, *, assigned_by: str = "") -> dict[str, Any]:
    """取消部门经理勾选/移出：仅当锁定来源为 org_manager 且角色为 dept_manager 时解锁。"""
    digits = _norm_phone(phone)
    with _LOCK:
        data = _load()
        assignments: dict = data.setdefault("assignments", {})
        sources: dict = data.setdefault("assignment_sources", {})
        before = _assignment_role(assignments.get(digits))
        src = str(sources.get(digits) or "") or None
        # 无来源标记的历史数据视为 manual，避免误清人手锁定
        if before != ROLE_DEPT_MANAGER:
            return {
                "phone": digits,
                "role": before,
                "role_label": role_label(before) if before else None,
                "role_locked": before is not None,
                "source": src,
                "applied": False,
                "skipped": True,
                "skip_code": "not_dept_manager",
                "message": "当前不是部门经理锁定，无需解锁",
            }
        if src != SOURCE_ORG_MANAGER:
            return {
                "phone": digits,
                "role": before,
                "role_label": role_label(before),
                "role_locked": True,
                "source": src or SOURCE_MANUAL,
                "applied": False,
                "skipped": True,
                "skip_code": "manual_lock",
                "message": "部门经理锁定来自角色管理手动分配，未自动解锁",
            }
        assignments.pop(digits, None)
        sources.pop(digits, None)
        logins: dict = data.setdefault("logins", {})
        if digits in logins and isinstance(logins[digits], dict):
            logins[digits]["role"] = ROLE_EMPLOYEE
        data["updated_at"] = int(time.time())
        if assigned_by:
            data["updated_by"] = assigned_by
        _save(data)
    bump_ticket_version_for_phone(digits)
    _audit_assign(digits, assigned_by, before, None, SOURCE_ORG_MANAGER)
    return {
        "phone": digits,
        "role": None,
        "role_label": None,
        "role_locked": False,
        "source": None,
        "applied": True,
        "skipped": False,
    }


def _audit_assign(
    phone: str,
    assigned_by: str,
    before: str | None,
    after: str | None,
    source: str,
) -> None:
    try:
        from app.services.org_audit import append_org_audit

        append_org_audit(
            {
                "action": "assign_role",
                "phone": phone,
                "actor_owner_id": assigned_by or "",
                "before_role": before,
                "after_role": after,
                "source": source,
            }
        )
    except Exception:  # noqa: BLE001
        logger.debug("assign_role audit skipped", exc_info=True)


def record_login(phone: str, role: str) -> None:
    digits = (phone or "").strip()
    if not digits:
        return
    with _LOCK:
        data = _load()
        logins: dict = data.setdefault("logins", {})
        logins[digits] = {
            "role": normalize_role(role),
            "at": int(time.time()),
        }
        if len(logins) > 200:
            ordered = sorted(logins.items(), key=lambda x: int(x[1].get("at") or 0), reverse=True)
            data["logins"] = dict(ordered[:200])
        _save(data)


def list_users() -> list[dict[str, Any]]:
    with _LOCK:
        data = _load()
        assignments: dict = data.get("assignments") or {}
        sources: dict = data.get("assignment_sources") or {}
        logins: dict = data.get("logins") or {}
    # 全部注册手机号账号也要渲染（即使尚未登录/未分配角色）
    from app.services import account_service

    registered = {
        str(row.get("phone") or "")
        for row in account_service.list_phone_accounts()
        if str(row.get("phone") or "")
    }
    phones = set(assignments.keys()) | set(logins.keys()) | registered
    items: list[dict[str, Any]] = []
    for phone in phones:
        digits = str(phone or "").strip()
        if not (digits.isdigit() and len(digits) == 11 and digits.startswith("1")):
            continue
        assigned = _assignment_role(assignments.get(phone))
        last = logins.get(phone) or {}
        items.append(
            {
                "phone": digits,
                "role": assigned,
                "role_label": role_label(assigned) if assigned else None,
                "role_locked": assigned is not None,
                "source": sources.get(phone) if assigned else None,
                "last_role": normalize_role(last.get("role")) if last.get("role") else None,
                "last_role_label": role_label(last.get("role")) if last.get("role") else None,
                "last_login_at": last.get("at"),
            }
        )
    items.sort(key=lambda x: int(x.get("last_login_at") or 0), reverse=True)
    return items


def get_assigned_role_for_owner_id(owner_id: str) -> str | None:
    """仅查管理员锁定分配（不含最近自选登录）。

    账号体系派生的 owner_id（用户名 → uuid5）也在此识别为管理员。
    """
    oid = (owner_id or "").strip()
    if not oid:
        return None
    from app.core.auth import owner_id_for_phone

    with _LOCK:
        data = _load()
        assignments: dict = data.get("assignments") or {}
    for phone, role in assignments.items():
        resolved = _assignment_role(role)
        if resolved and owner_id_for_phone(str(phone)) == oid:
            return resolved
    # 账号（用户名）派生的 owner：注册即管理员
    from app.services import account_service

    return account_service.get_role_for_owner_id(oid)


def get_role_for_owner_id(owner_id: str) -> str | None:
    """按登录 owner_id 反查手机号绑定/最近登录角色，避免客户端伪造 X-Demo-Role。"""
    oid = (owner_id or "").strip()
    if not oid:
        return None
    from app.core.auth import owner_id_for_phone

    assigned = get_assigned_role_for_owner_id(oid)
    if assigned:
        return assigned

    with _LOCK:
        data = _load()
        logins: dict = data.get("logins") or {}
    # 最近登录优先
    ordered = sorted(
        logins.items(),
        key=lambda x: int((x[1] or {}).get("at") or 0),
        reverse=True,
    )
    for phone, info in ordered:
        if owner_id_for_phone(str(phone)) == oid:
            role = (info or {}).get("role")
            if role:
                return normalize_role(str(role))
    return None


def role_catalog() -> list[dict[str, str]]:
    return [
        {
            "code": str(v["code"]),
            "label": str(v["label"]),
            "desc": str(v["desc"]),
        }
        for v in ROLE_DEFS.values()
    ]
