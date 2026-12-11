"""考勤资源范围：SELF / TEAM / ORG，与 RBAC 权限对齐。

有部门成员图后：
- TEAM 跨人「明细读」：有 attendance:review/admin 可跨部门；仅有 attendance:team 时按本部门 owner_id 过滤后放行
- 跨人「敏感读」（申诉/事件/审计/补卡列表）仍需 review/admin
"""

from __future__ import annotations

from enum import Enum

from fastapi import HTTPException

from app.core.rbac import has_permission


class AttendanceScope(str, Enum):
    SELF = "SELF"
    TEAM = "TEAM"
    ORG = "ORG"


def normalize_scope_token(raw: str | None) -> str:
    """兼容旧 API：self|all|team|org → 大写枚举名。"""
    token = (raw or "self").strip().lower()
    if token in {"self", "me"}:
        return AttendanceScope.SELF.value
    if token in {"all", "team"}:
        return AttendanceScope.TEAM.value
    if token in {"org", "organization"}:
        return AttendanceScope.ORG.value
    upper = token.upper()
    if upper in {s.value for s in AttendanceScope}:
        return upper
    return AttendanceScope.SELF.value


def resolve_scope(role: str | None, requested: str | None) -> AttendanceScope:
    """按角色能力收敛请求的 scope；越权则 403。"""
    wanted = AttendanceScope(normalize_scope_token(requested))
    if wanted == AttendanceScope.SELF:
        if not has_permission(role, "attendance:self") and not has_permission(role, "*"):
            raise HTTPException(status_code=403, detail="当前角色缺少权限：attendance:self")
        return AttendanceScope.SELF
    if wanted == AttendanceScope.TEAM:
        if not has_permission(role, "attendance:team") and not has_permission(role, "*"):
            raise HTTPException(status_code=403, detail="当前角色缺少权限：attendance:team")
        return AttendanceScope.TEAM
    if not has_permission(role, "attendance:admin") and not has_permission(role, "*"):
        raise HTTPException(status_code=403, detail="当前角色缺少权限：attendance:admin")
    return AttendanceScope.ORG


def scope_is_cross_owner(scope: AttendanceScope) -> bool:
    return scope in {AttendanceScope.TEAM, AttendanceScope.ORG}


def can_cross_owner_review(role: str | None) -> bool:
    return bool(
        has_permission(role, "attendance:review")
        or has_permission(role, "*")
        or has_permission(role, "attendance:admin")
    )


def require_cross_owner_review(role: str | None) -> None:
    """跨人敏感列表（补卡待审/申诉/事件/审计）需 review 或 admin。"""
    if can_cross_owner_review(role):
        return
    raise HTTPException(status_code=403, detail="当前角色缺少权限：attendance:review")


def require_cross_owner_data(role: str | None) -> None:
    """跨人明细数据需 review/admin（无部门过滤时的硬闸门）。"""
    require_cross_owner_review(role)


def can_team_detail_with_dept(role: str | None) -> bool:
    """仅有 team 时，允许读经部门过滤后的跨人明细。"""
    return bool(
        has_permission(role, "attendance:team")
        or has_permission(role, "attendance:review")
        or has_permission(role, "attendance:admin")
        or has_permission(role, "*")
    )
