"""账号存储：用户名密码（旧）+ 手机号密码（现行）。

与 rbac_assignment 同风格：JSON storage 持久化 + 线程锁保护。
密码使用标准库 hashlib.scrypt（含随机 salt），不引入额外依赖。
登录成功后沿用现有 owner ticket（HMAC）机制签发身份，账密仅在注册/登录时校验一次。

手机号账号与用户名账号共存于 accounts.json 的不同键下：
- ``accounts``：旧的用户名账号（注册即管理员，保留兼容）
- ``phone_accounts``：手机号账号，owner_id 与 rbac_assignment/短信登录共用
  ``owner_id_for_phone``，角色由 rbac_assignment 决定（默认员工）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from app.core.rbac import ROLE_ADMIN, ROLE_EMPLOYEE

logger = logging.getLogger("app.services.account_service")

_STORAGE = Path(__file__).resolve().parents[2] / "storage"
_FILE = _STORAGE / "accounts.json"
_LOCK = threading.Lock()

# 命名空间：与 phone/email/ demo 相互独立，避免 owner_id 冲突
_NS = uuid.NAMESPACE_URL
_OWNER_NAMESPACE_KEY = "aioffice:user:account:"

USERNAME_MIN = 3
USERNAME_MAX = 32
PASSWORD_MIN = 8
PASSWORD_MAX = 72
PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
PHONE_ACCOUNTS_KEY = "phone_accounts"

# scrypt 参数（内存敏感，避免在每请求路径上被滥用；登录/注册频率本来极低）
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SALT_BYTES = 16
_DKLEN = 32


def _empty() -> dict[str, Any]:
    return {"accounts": {}, PHONE_ACCOUNTS_KEY: {}}


def _load() -> dict[str, Any]:
    if not _FILE.exists():
        return _empty()
    try:
        raw = json.loads(_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return _empty()
        raw.setdefault("accounts", {})
        raw.setdefault(PHONE_ACCOUNTS_KEY, {})
        return raw
    except Exception:  # noqa: BLE001
        return _empty()


def _save(data: dict[str, Any]) -> None:
    _STORAGE.mkdir(parents=True, exist_ok=True)
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_FILE)


def _validate_username(username: str) -> str:
    name = (username or "").strip()
    if not USERNAME_MIN <= len(name) <= USERNAME_MAX:
        raise ValueError(f"用户名长度须为 {USERNAME_MIN}~{USERNAME_MAX} 个字符")
    return name


def _validate_password(password: str) -> str:
    pw = password or ""
    if not PASSWORD_MIN <= len(pw) <= PASSWORD_MAX:
        raise ValueError(f"密码长度须为 {PASSWORD_MIN}~{PASSWORD_MAX} 个字符")
    if pw != pw.strip():
        raise ValueError("密码首尾不能为空白字符")
    return pw


def owner_id_for_username(username: str) -> str:
    """由用户名派生稳定 owner_id（跨进程一致），命名空间独立于手机号。"""
    name = (username or "").strip().lower()
    return str(uuid.uuid5(_NS, f"{_OWNER_NAMESPACE_KEY}{name}"))


def _hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    """返回 (salt_hex, hash_hex)，scrypt 加盐哈希。"""
    if salt is None:
        salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_DKLEN,
    )
    return salt.hex(), digest.hex()


def _verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    if not salt_hex or not hash_hex:
        return False
    try:
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False
    try:
        got = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=_DKLEN,
        )
    except (ValueError, TypeError):
        return False
    return secrets.compare_digest(got, expected)


def account_exists(username: str) -> bool:
    name = (username or "").strip()
    if not name:
        return False
    with _LOCK:
        data = _load()
        accounts: dict = data.get("accounts") or {}
    return name in accounts


def register(username: str, password: str) -> dict[str, Any]:
    """注册账号，角色硬编码管理员。用户名已存在抛 ValueError。"""
    name = _validate_username(username)
    pw = _validate_password(password)
    oid = owner_id_for_username(name)
    salt_hex, hash_hex = _hash_password(pw)
    with _LOCK:
        data = _load()
        accounts: dict = data.setdefault("accounts", {})
        if name in accounts:
            raise ValueError("用户名已存在，请换一个")
        accounts[name] = {
            "owner_id": oid,
            "salt": salt_hex,
            "pwd_hash": hash_hex,
            "role": ROLE_ADMIN,
            "created_at": int(time.time()),
        }
        data["updated_at"] = int(time.time())
        _save(data)
    return {"username": name, "owner_id": oid, "role": ROLE_ADMIN}


def verify_login(username: str, password: str) -> dict[str, Any]:
    """账密校验：成功返回账号记录，失败 raise ValueError。"""
    name = _validate_username(username)
    pw = password or ""
    with _LOCK:
        data = _load()
        accounts: dict = data.get("accounts") or {}
        record = accounts.get(name)
    # 统一错误文案，避免用户名枚举
    if not record:
        raise ValueError("用户名或密码错误")
    salt_hex = str(record.get("salt") or "")
    hash_hex = str(record.get("pwd_hash") or "")
    if not _verify_password(pw, salt_hex, hash_hex):
        raise ValueError("用户名或密码错误")
    return dict(record, username=name)


def get_role_for_owner_id(owner_id: str) -> str | None:
    """若 owner_id 由某用户名派生则返回其角色（恒为 admin），否则 None。"""
    oid = (owner_id or "").strip()
    if not oid:
        return None
    with _LOCK:
        data = _load()
        accounts: dict = data.get("accounts") or {}
    for name, record in accounts.items():
        if isinstance(record, dict) and str(record.get("owner_id") or "") == oid:
            return str(record.get("role") or ROLE_ADMIN)
    return None


def find_account_for_owner_id(owner_id: str) -> dict[str, Any] | None:
    """按 owner_id 反查账号记录（不含密码盐与哈希）。

    返回 {"kind": "username"|"phone", "username"/"phone": ..., "role": ...}；
    未命中返回 None（如演示账号、临时票据用户）。
    """
    oid = (owner_id or "").strip()
    if not oid:
        return None
    with _LOCK:
        data = _load()
        accounts: dict = data.get("accounts") or {}
        phone_accounts: dict = data.get(PHONE_ACCOUNTS_KEY) or {}
    for name, record in accounts.items():
        if isinstance(record, dict) and str(record.get("owner_id") or "") == oid:
            return {
                "kind": "username",
                "username": str(name),
                "phone": "",
                "role": str(record.get("role") or ROLE_ADMIN),
                "created_at": record.get("created_at"),
            }
    for phone, record in phone_accounts.items():
        if isinstance(record, dict) and str(record.get("owner_id") or "") == oid:
            return {
                "kind": "phone",
                "username": "",
                "phone": str(phone),
                "role": str(record.get("role") or ROLE_EMPLOYEE),
                "created_at": record.get("created_at"),
            }
    return None


# ── 手机号 + 密码账号（注册页 / 登录页使用）────────────────────────


def _validate_phone(phone: str) -> str:
    digits = (phone or "").strip()
    if not PHONE_RE.match(digits):
        raise ValueError("手机号格式不正确，请输入 11 位中国大陆手机号")
    return digits


def owner_id_for_phone_account(phone: str) -> str:
    """手机号账号的 owner_id：与短信登录、RBAC 角色绑定共用同一命名空间。"""
    from app.core.auth import owner_id_for_phone

    return owner_id_for_phone(_validate_phone(phone))


def phone_account_exists(phone: str) -> bool:
    digits = (phone or "").strip()
    if not digits:
        return False
    with _LOCK:
        data = _load()
        accounts: dict = data.get(PHONE_ACCOUNTS_KEY) or {}
    return digits in accounts


def register_phone_account(
    phone: str,
    password: str,
    role: str = ROLE_EMPLOYEE,
    name: str | None = None,
) -> dict[str, Any]:
    """注册手机号账号。角色默认员工，最终角色以 rbac_assignment 分配为准。"""
    digits = _validate_phone(phone)
    pw = _validate_password(password)
    oid = owner_id_for_phone_account(digits)
    salt_hex, hash_hex = _hash_password(pw)
    with _LOCK:
        data = _load()
        accounts: dict = data.setdefault(PHONE_ACCOUNTS_KEY, {})
        if digits in accounts:
            raise ValueError("该手机号已注册，请直接登录")
        record: dict[str, Any] = {
            "phone": digits,
            "owner_id": oid,
            "salt": salt_hex,
            "pwd_hash": hash_hex,
            "role": role,
            "created_at": int(time.time()),
        }
        display = (name or "").strip()
        if display:
            record["name"] = display
        accounts[digits] = record
        data["updated_at"] = int(time.time())
        _save(data)
    return {"phone": digits, "owner_id": oid, "role": role, "name": (name or "").strip()}


def get_phone_account_name(phone: str) -> str | None:
    """读取手机号注册账号时填写的用户名；未填写返回 None。"""
    try:
        digits = _validate_phone(phone)
    except Exception:
        return None
    with _LOCK:
        data = _load()
        accounts: dict = data.get(PHONE_ACCOUNTS_KEY) or {}
        record = accounts.get(digits) or {}
    if not isinstance(record, dict):
        return None
    display = str(record.get("name") or "").strip()
    return display or None


def verify_phone_login(phone: str, password: str) -> dict[str, Any]:
    """手机号 + 密码校验：成功返回账号记录，失败抛 ValueError。"""
    digits = _validate_phone(phone)
    pw = password or ""
    with _LOCK:
        data = _load()
        accounts: dict = data.get(PHONE_ACCOUNTS_KEY) or {}
        record = accounts.get(digits)
    if not record:
        raise ValueError("手机号或密码错误")
    if not _verify_password(pw, str(record.get("salt") or ""), str(record.get("pwd_hash") or "")):
        raise ValueError("手机号或密码错误")
    return dict(record, phone=digits)


def list_phone_accounts() -> list[dict[str, Any]]:
    """列出全部手机号注册账号（脱敏字段）。"""
    with _LOCK:
        data = _load()
        accounts: dict = data.get(PHONE_ACCOUNTS_KEY) or {}
    items = []
    for phone, record in accounts.items():
        if not isinstance(record, dict):
            continue
        items.append(
            {
                "phone": str(phone),
                "owner_id": str(record.get("owner_id") or ""),
                "role": str(record.get("role") or ROLE_EMPLOYEE),
                "created_at": record.get("created_at"),
            }
        )
    items.sort(key=lambda x: int(x.get("created_at") or 0), reverse=True)
    return items


# ── 内置演示账号：5 种身份各一个，统一密码 ─────────────────────────

SEED_PASSWORD = "12345678"
# 演示账号自动注入开关：已关闭，系统仅保留唯一的超级管理员 admin。
# 如需恢复 5 个手机号演示账号，把下面改为 True。
SEED_PHONE_ACCOUNTS_ENABLED = False
PHONE_SEED_USERNAMES: tuple[tuple[str, str], ...] = (
    ("员工", "13800000001"),
    ("部门经理", "13800000002"),
    ("HR", "13800000003"),
    ("财务", "13800000004"),
    ("管理员", "13800000005"),
)
_SEED_ROLE_BY_LABEL = {
    "员工": ROLE_EMPLOYEE,
    "部门经理": "dept_manager",
    "HR": "hr",
    "财务": "finance",
    "管理员": ROLE_ADMIN,
}


def ensure_phone_seed_users() -> int:
    """幂等注入 5 个演示账号并锁定对应身份；返回本次新建数量。"""
    if not SEED_PHONE_ACCOUNTS_ENABLED:
        return 0
    from app.core.config import get_settings
    if get_settings().app_env == "production":
        return 0
    from app.services import rbac_assignment

    created = 0
    for _label, phone in PHONE_SEED_USERNAMES:
        role = _SEED_ROLE_BY_LABEL[_label]
        if not phone_account_exists(phone):
            register_phone_account(phone, SEED_PASSWORD, role=role)
            created += 1
        # 角色锁定以 rbac_assignment 为准，保证系统设置-角色管理可见
        if rbac_assignment.get_assigned_role(phone) != role:
            rbac_assignment.set_assigned_role(
                phone, role, assigned_by="system_seed", source="seed"
            )
    return created