"""服务端签发 owner 身份票据（C-01 修复 + 角色绑定 + 版本吊销）。

票据 payload = owner_id:expiry:role:tv
- 旧格式 owner_id:expiry → 角色 employee、tv=0
- 旧格式 owner_id:expiry:role → tv=0
角色变更时 bump tv，旧票立即失效。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import time
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger("core.owner_ticket")

_STORAGE_DIR = Path(__file__).resolve().parents[2] / "storage"
_DEV_SECRET_FILE = _STORAGE_DIR / ".owner_ticket_secret"

_secret_cache: str | None = None

# 兼容：无角色 claim 的旧票
_DEFAULT_ROLE = "employee"


def _load_secret() -> str:
    global _secret_cache
    if _secret_cache is not None:
        return _secret_cache
    configured = (settings.owner_ticket_secret or "").strip()
    if configured:
        _secret_cache = configured
        return configured
    try:
        if _DEV_SECRET_FILE.exists():
            _secret_cache = _DEV_SECRET_FILE.read_text(encoding="utf-8").strip()
        else:
            _STORAGE_DIR.mkdir(parents=True, exist_ok=True)
            _secret_cache = secrets.token_hex(32)
            _DEV_SECRET_FILE.write_text(_secret_cache, encoding="utf-8")
        logger.warning(
            "OWNER_TICKET_SECRET 未配置，使用 %s 文件回退密钥（仅限开发环境）",
            _DEV_SECRET_FILE,
        )
    except OSError:
        _secret_cache = secrets.token_hex(32)
        logger.warning("无法读写 owner ticket 密钥文件，使用进程内临时密钥")
    return _secret_cache


def _sign(payload: str) -> str:
    return hmac.new(
        _load_secret().encode(), payload.encode(), hashlib.sha256
    ).hexdigest()


def _current_ticket_version(owner_id: str) -> int:
    try:
        from app.services import rbac_assignment

        return int(rbac_assignment.get_ticket_version(owner_id))
    except Exception:  # noqa: BLE001
        return 0


def issue_owner_ticket(owner_id: str, role: str | None = None) -> tuple[str, int]:
    """为 owner_id 签发票据，返回 (ticket, expiry_unix)。含角色与版本防伪。"""
    from app.core.rbac import normalize_role

    role_code = normalize_role(role)
    tv = _current_ticket_version(owner_id)
    expiry = int(time.time()) + int(settings.owner_ticket_ttl_seconds)
    payload = f"{owner_id}:{expiry}:{role_code}:{tv}"
    b64 = base64.urlsafe_b64encode(payload.encode()).rstrip(b"=").decode()
    return f"{b64}.{_sign(payload)}", expiry


def _decode_ticket_parts(
    owner_id: str, ticket: str | None
) -> tuple[str, str, int, int] | None:
    """解析并校验签名/归属/过期，不校验版本。返回 (payload, role, tv, expiry)。"""
    if not ticket:
        return None
    try:
        b64, sig = ticket.rsplit(".", 1)
        payload = base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4)).decode()
        parts = payload.split(":")
        if len(parts) == 2:
            claimed_owner, expiry_str = parts
            role = _DEFAULT_ROLE
            tv = 0
        elif len(parts) == 3:
            claimed_owner, expiry_str, role = parts
            tv = 0
        elif len(parts) >= 4:
            claimed_owner, expiry_str, role, tv_str = parts[0], parts[1], parts[2], parts[3]
            tv = int(tv_str)
        else:
            return None
        expiry = int(expiry_str)
    except Exception:
        return None
    if claimed_owner != owner_id:
        return None
    if expiry < int(time.time()):
        return None
    if not hmac.compare_digest(_sign(payload), sig):
        return None
    from app.core.rbac import normalize_role

    return payload, normalize_role(role), tv, expiry


def _parse_ticket_payload(owner_id: str, ticket: str | None) -> tuple[str, str, int] | None:
    """成功返回 (payload, role, tv)；失败 None（含版本过期）。"""
    decoded = _decode_ticket_parts(owner_id, ticket)
    if not decoded:
        return None
    payload, role, tv, _expiry = decoded
    # 角色变更后 bump 的版本：旧票立即拒绝
    if tv != _current_ticket_version(owner_id):
        return None
    return payload, role, tv


def inspect_owner_ticket(owner_id: str, ticket: str | None) -> str:
    """返回 valid | revoked | invalid。revoked=签名仍有效但版本已吊销（角色变更）。"""
    decoded = _decode_ticket_parts(owner_id, ticket)
    if not decoded:
        return "invalid"
    _payload, _role, tv, _expiry = decoded
    if tv != _current_ticket_version(owner_id):
        return "revoked"
    return "valid"


def verify_owner_ticket(owner_id: str, ticket: str | None) -> bool:
    """校验票据归属、有效期与版本（常量时间比较签名）。"""
    return _parse_ticket_payload(owner_id, ticket) is not None


def role_from_ticket(owner_id: str, ticket: str | None) -> str | None:
    """从有效票据读取绑定角色；无效返回 None。"""
    parsed = _parse_ticket_payload(owner_id, ticket)
    if not parsed:
        return None
    return parsed[1]