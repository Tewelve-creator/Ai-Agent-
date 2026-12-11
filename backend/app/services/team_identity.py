"""团队可见身份脱敏：避免 owner_id(手机派生)+尾号组合可撞号。"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from app.core.config import settings
from app.core.rbac import has_permission


def _hmac_key() -> bytes:
    raw = (
        getattr(settings, "owner_ticket_secret", None)
        or getattr(settings, "secret_key", None)
        or getattr(settings, "jwt_secret", None)
        or "aioffice-org-display"
    )
    return str(raw).encode("utf-8")


def team_display_id(owner_id: str, *, scope_key: str = "org") -> str:
    msg = f"{scope_key}:{owner_id or ''}".encode("utf-8")
    return hmac.new(_hmac_key(), msg, hashlib.sha256).hexdigest()[:16]


def can_see_raw_owner_id(role: str | None) -> bool:
    return bool(
        has_permission(role, "attendance:review")
        or has_permission(role, "attendance:admin")
        or has_permission(role, "*")
    )


def redact_team_row(row: dict[str, Any], *, role: str | None, scope_key: str = "org") -> dict[str, Any]:
    """经理视图去掉可逆 owner_id；保留 display_id + 尾号。"""
    out = dict(row)
    oid = str(out.get("owner_id") or "")
    out["display_id"] = team_display_id(oid, scope_key=scope_key) if oid else ""
    if not can_see_raw_owner_id(role):
        out.pop("owner_id", None)
    return out


def redact_team_rows(
    rows: list[dict[str, Any]], *, role: str | None, scope_key: str = "org"
) -> list[dict[str, Any]]:
    return [redact_team_row(r, role=role, scope_key=scope_key) for r in rows]
