"""个人资料：按 owner_id 保存当前登录用户可编辑的资料覆盖值。

设计约束：
- 仅保存展示层字段（显示名 / 邮箱 / 联系电话），不触碰账号凭据与角色分配；
- 身份标识 owner_id 由用户名或手机号派生，修改资料绝不改变 owner_id，
  因此不会影响已签发票据、角色绑定与数据归属；
- 与 settings_service 的偏好存储分离，避免偏好接口承载身份信息。
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from app.core.rbac import role_label

_STORAGE = Path(__file__).resolve().parents[2] / "storage"
_FILE = _STORAGE / "user_profiles.json"
_LOCK = threading.Lock()

DISPLAY_NAME_MIN = 1
DISPLAY_NAME_MAX = 32
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")

# 前端可编辑字段白名单（新增字段需同步前端表单）
EDITABLE_FIELDS = ("display_name", "email", "contact_phone")


def _empty() -> dict[str, Any]:
    return {"profiles": {}}


def _load() -> dict[str, Any]:
    if not _FILE.exists():
        return _empty()
    try:
        raw = json.loads(_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return _empty()
        raw.setdefault("profiles", {})
        return raw
    except Exception:  # noqa: BLE001
        return _empty()


def _save(data: dict[str, Any]) -> None:
    _STORAGE.mkdir(parents=True, exist_ok=True)
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_FILE)


def _validate_display_name(value: str) -> str:
    name = (value or "").strip()
    if not (DISPLAY_NAME_MIN <= len(name) <= DISPLAY_NAME_MAX):
        raise ValueError(f"显示名长度须为 {DISPLAY_NAME_MIN}~{DISPLAY_NAME_MAX} 个字符")
    return name


def _validate_email(value: str) -> str:
    mail = (value or "").strip()
    if not mail:
        return ""
    if len(mail) > 64 or not _EMAIL_RE.match(mail):
        raise ValueError("邮箱格式不正确")
    return mail


def _validate_contact_phone(value: str) -> str:
    phone = (value or "").strip()
    if not phone:
        return ""
    if not _PHONE_RE.match(phone):
        raise ValueError("联系电话须为 11 位中国大陆手机号")
    return phone


def _account_defaults(owner_id: str) -> dict[str, str]:
    """账号体系下的默认展示信息：用户名账号用用户名，手机号账号用手机号。"""
    from app.services import account_service

    record = account_service.find_account_for_owner_id(owner_id)
    if not record:
        return {"username": "", "account_phone": "", "default_name": ""}
    if record.get("kind") == "username":
        name = str(record.get("username") or "")
        return {"username": name, "account_phone": "", "default_name": name}
    phone = str(record.get("phone") or "")
    return {
        "username": "",
        "account_phone": phone,
        "default_name": f"用户{phone[-4:]}" if phone else "",
    }


def get_profile(owner_id: str) -> dict[str, Any]:
    """返回当前用户的资料视图（覆盖值优先，缺省回退账号信息）。"""
    oid = (owner_id or "").strip()
    if not oid:
        raise ValueError("缺少身份标识")
    with _LOCK:
        raw = (_load().get("profiles") or {}).get(oid) or {}
    defaults = _account_defaults(oid)
    stored_name = str(raw.get("display_name") or "").strip()
    stored_email = str(raw.get("email") or "").strip()
    stored_phone = str(raw.get("contact_phone") or "").strip()
    return {
        "owner_id": oid,
        "kind": "username" if defaults["username"] else ("phone" if defaults["account_phone"] else "guest"),
        "username": defaults["username"],
        "account_phone": defaults["account_phone"],
        "display_name": stored_name or defaults["default_name"],
        "email": stored_email,
        "contact_phone": stored_phone or defaults["account_phone"],
        "updated_at": raw.get("updated_at"),
        "editable_fields": list(EDITABLE_FIELDS),
    }


def update_profile(owner_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    """更新可编辑字段；未传字段保持原值。返回更新后的资料视图。"""
    oid = (owner_id or "").strip()
    if not oid:
        raise ValueError("缺少身份标识")

    updates: dict[str, Any] = {}
    if patch.get("display_name") is not None:
        updates["display_name"] = _validate_display_name(str(patch["display_name"]))
    if patch.get("email") is not None:
        updates["email"] = _validate_email(str(patch["email"]))
    if patch.get("contact_phone") is not None:
        updates["contact_phone"] = _validate_contact_phone(str(patch["contact_phone"]))
    if not updates:
        raise ValueError("没有可更新的字段")

    with _LOCK:
        data = _load()
        profiles: dict = data.setdefault("profiles", {})
        current = dict(profiles.get(oid) or {})
        current.update(updates)
        current["updated_at"] = int(time.time())
        profiles[oid] = current
        data["updated_at"] = int(time.time())
        _save(data)

    return get_profile(oid)


def role_view(role: str) -> dict[str, str]:
    """角色视图：供资料接口回显角色文案，避免前端二次请求。"""
    code = (role or "employee").strip()
    return {"role": code, "role_label": role_label(code)}
