"""轻量客户端身份：X-Owner-Id + X-Owner-Ticket 隔离会话与文件；
分享链接受 X-Share-Token 授权只读/续聊。

C-01 修复：X-Owner-Id 必须携带服务端签发的 HMAC 票据（X-Owner-Ticket），
无法再被任意伪造；票据经 /auth/ticket 签发、/auth/refresh 续期。
"""

import re
import uuid

from fastapi import Depends, Header, HTTPException

from app.core.config import settings
from app.core.owner_ticket import role_from_ticket, verify_owner_ticket

_OWNER_ID_RE = re.compile(r"^[a-f0-9-]{36}$", re.I)


def normalize_owner_id(raw: str | None) -> str:
    value = (raw or "").strip()
    if value and _OWNER_ID_RE.match(value):
        return value
    raise HTTPException(status_code=401, detail="缺少或无效的身份标识，请刷新页面后重试")


def get_owner_id(
    x_owner_id: str | None = Header(default=None, alias="X-Owner-Id"),
    x_owner_ticket: str | None = Header(default=None, alias="X-Owner-Ticket"),
) -> str:
    value = normalize_owner_id(x_owner_id)
    if not verify_owner_ticket(value, x_owner_ticket):
        raise HTTPException(status_code=401, detail="身份票据无效或已过期，请刷新后重试")
    return value


def get_demo_role(
    x_demo_role: str | None = Header(default=None, alias="X-Demo-Role"),
    x_owner_ticket: str | None = Header(default=None, alias="X-Owner-Ticket"),
    owner_id: str = Depends(get_owner_id),
) -> str:
    """体验角色解析（禁止客户端头提权）。

    优先级：
    1. 管理员锁定的手机号角色（assignments）
    2. 仅当允许自选角色的演示环境：票内角色 claim
    3. 默认 employee（解绑后不回退旧票/登录记录里的高权限）
    """
    from app.core.config import get_settings
    from app.core.rbac import ROLE_EMPLOYEE
    from app.services import rbac_assignment

    # 保留参数以兼容旧客户端头，但它绝不参与鉴权。
    _ = x_demo_role

    assigned = rbac_assignment.get_assigned_role_for_owner_id(owner_id)
    if assigned:
        return assigned

    settings = get_settings()
    env = (settings.app_env or "").strip().lower()
    can_self_select = bool(settings.allow_self_select_roles) and env in {
        "development",
        "local",
    }
    if can_self_select:
        ticket_role = role_from_ticket(owner_id, x_owner_ticket)
        if ticket_role:
            return ticket_role
    # 账号体系（用户名→uuid5）派生的 owner：注册即管理员
    from app.services import account_service

    account_role = account_service.get_role_for_owner_id(owner_id)
    if account_role:
        return account_role
    return ROLE_EMPLOYEE


def require_perm(perm: str):
    """FastAPI 依赖工厂：校验体验角色是否具备指定权限。"""

    def _dep(role: str = Depends(get_demo_role)) -> str:
        from app.core.rbac import has_permission

        if not has_permission(role, perm):
            raise HTTPException(status_code=403, detail=f"当前角色缺少权限：{perm}")
        return role

    return _dep


def get_owner_scope(
    x_owner_id: str | None = Header(default=None, alias="X-Owner-Id"),
    x_owner_ticket: str | None = Header(default=None, alias="X-Owner-Ticket"),
) -> str:
    """已登录返回 owner_id；无有效票据时返回空串（编排内部调用兼容）。"""
    raw = (x_owner_id or "").strip()
    if not raw or not _OWNER_ID_RE.match(raw):
        return ""
    if verify_owner_ticket(raw, x_owner_ticket):
        return raw
    return ""


def get_optional_share_token(
    x_share_token: str | None = Header(default=None, alias="X-Share-Token"),
) -> str | None:
    token = (x_share_token or "").strip()
    return token or None


def new_owner_id() -> str:
    return str(uuid.uuid4())


def owner_id_for_email(email: str) -> str:
    addr = (email or "").strip().lower()
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"aioffice:user:{addr}"))


def owner_id_for_phone(phone: str) -> str:
    digits = (phone or "").strip()
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"aioffice:user:phone:{digits}"))


# boss + 多名演示下属（PC 派发台可选；小程序主演示仍用 staff=小李）
DEMO_ACCOUNT_KEYS = frozenset(
    {"boss", "staff", "staff_wang", "staff_zhang", "staff_zhao"}
)
DEMO_STAFF_KEYS: tuple[str, ...] = ("staff", "staff_wang", "staff_zhang", "staff_zhao")

_DEMO_ACCOUNT_META: dict[str, dict[str, str]] = {
    "boss": {
        "account_key": "boss",
        "name": "王主管",
        "title": "销售经理",
        "role": "boss",
    },
    "staff": {
        "account_key": "staff",
        "name": "小李专员",
        "title": "销售专员",
        "role": "staff",
    },
    "staff_wang": {
        "account_key": "staff_wang",
        "name": "小王专员",
        "title": "运营专员",
        "role": "staff",
    },
    "staff_zhang": {
        "account_key": "staff_zhang",
        "name": "小张专员",
        "title": "客服专员",
        "role": "staff",
    },
    "staff_zhao": {
        "account_key": "staff_zhao",
        "name": "小赵专员",
        "title": "技术专员",
        "role": "staff",
    },
}


def owner_id_for_demo_account(account_key: str) -> str:
    """小程序/PC 演示账号稳定 owner（王主管 + 多名下属），跨重装一致。"""
    key = (account_key or "").strip().lower()
    if key not in DEMO_ACCOUNT_KEYS:
        key = "staff"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"aioffice:demo:mp:{key}"))


def demo_account_meta(account_key: str) -> dict[str, str]:
    key = (account_key or "").strip().lower()
    return dict(_DEMO_ACCOUNT_META.get(key) or _DEMO_ACCOUNT_META["staff"])


def list_demo_staff_meta() -> list[dict[str, str]]:
    """PC 派发 / 全体下发用的演示下属花名册。"""
    return [demo_account_meta(k) for k in DEMO_STAFF_KEYS]


def configured_admin_ids() -> set[str]:
    return {
        owner_id_for_email(email)
        for email in (settings.admin_emails or "").split(",")
        if email.strip()
    }


def is_admin(owner_id: str) -> bool:
    """是否管理员。空 ADMIN_EMAILS 时恒为 False（除非显式开启开发旁路）。"""
    configured = configured_admin_ids()
    if owner_id in configured:
        return True
    env = (settings.app_env or "").strip().lower()
    if bool(getattr(settings, "admin_dev_bypass", False)) and env in {"development", "local"}:
        return True
    return False


def require_admin(owner_id: str = Depends(get_owner_id)) -> str:
    if not is_admin(owner_id):
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return owner_id
