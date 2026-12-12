"""登录验证码：阿里云短信真实下发 + 本地校验 + 可选开发演示回显。"""

from __future__ import annotations

import json
import re
import secrets
import time
from dataclasses import dataclass

from pydantic import BaseModel, Field, field_validator

from app.core.config import get_settings
from app.core.rbac import ROLE_ADMIN
from app.services import aliyun_sms
from app.services.settings_service import get_effective_feature

_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")


class SendCodeRequest(BaseModel):
    phone: str = Field(..., min_length=11, max_length=11)

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, value: str) -> str:
        phone = (value or "").strip()
        if not _PHONE_RE.match(phone):
            raise ValueError("手机号格式不正确")
        return phone


class LoginByCodeRequest(BaseModel):
    phone: str = Field(..., min_length=11, max_length=11)
    code: str = Field(..., min_length=4, max_length=8)
    role: str = Field(
        "employee",
        description="已废弃：登录页不再自选身份；仅当 ALLOW_SELF_SELECT_ROLES 且本地环境时生效",
    )

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, value: str) -> str:
        phone = (value or "").strip()
        if not _PHONE_RE.match(phone):
            raise ValueError("手机号格式不正确")
        return phone


class SendCodeData(BaseModel):
    phone: str
    expire_seconds: int = 300
    cooldown_seconds: int = 60
    demo_code: str | None = None
    tip: str = ""
    delivered: bool = False


class LoginData(BaseModel):
    token: str
    phone: str
    email: str = ""
    name: str
    owner_id: str
    ticket: str
    expires_at: int
    role: str = "employee"
    role_label: str = "员工"
    permissions: list[str] = Field(default_factory=list)
    role_locked: bool = False
    role_source: str = "self"  # assigned | self


@dataclass
class _CodeEntry:
    code: str
    expire_at: float
    sent_at: float
    attempts: int = 0


_CODES: dict[str, _CodeEntry] = {}
CODE_TTL = 300
SEND_COOLDOWN = 60
_REDIS_PREFIX = "auth:login_code:"


def _norm_phone(phone: str) -> str:
    return (phone or "").strip()


def _redis_client():
    try:
        from app.services.cache_helper import _get_redis

        return _get_redis()
    except Exception:  # noqa: BLE001
        return None


def _save_code(addr: str, entry: _CodeEntry) -> None:
    _CODES[addr] = entry
    client = _redis_client()
    if not client:
        return
    try:
        payload = json.dumps(
            {
                "code": entry.code,
                "expire_at": entry.expire_at,
                "sent_at": entry.sent_at,
                "attempts": entry.attempts,
            },
            ensure_ascii=False,
        )
        client.set(_REDIS_PREFIX + addr, payload, ex=CODE_TTL)
    except Exception:  # noqa: BLE001
        pass


def _load_code(addr: str) -> _CodeEntry | None:
    entry = _CODES.get(addr)
    if entry:
        return entry
    client = _redis_client()
    if not client:
        return None
    try:
        raw = client.get(_REDIS_PREFIX + addr)
        if not raw:
            return None
        data = json.loads(raw)
        entry = _CodeEntry(
            code=str(data["code"]),
            expire_at=float(data["expire_at"]),
            sent_at=float(data["sent_at"]),
            attempts=int(data.get("attempts", 0)),
        )
        _CODES[addr] = entry
        return entry
    except Exception:  # noqa: BLE001
        return None


def _delete_code(addr: str) -> None:
    _CODES.pop(addr, None)
    client = _redis_client()
    if client:
        try:
            client.delete(_REDIS_PREFIX + addr)
        except Exception:  # noqa: BLE001
            pass


def _should_echo_code() -> bool:
    settings = get_settings()
    if (settings.app_env or "").strip().lower() == "production":
        return False
    if get_effective_feature("auth_demo_echo_code", settings.auth_demo_echo_code):
        return True
    # 本地开发未配短信时自动演示回显，避免被 Redis 功能开关误关后无法登录
    env = (settings.app_env or "").strip().lower()
    if env in {"development", "local", "dev", "test"} and not aliyun_sms.aliyun_sms_configured():
        return True
    return False


def _issue_login(phone: str, role: str | None = None, name: str | None = None) -> LoginData:
    from app.core.auth import owner_id_for_phone
    from app.core.owner_ticket import issue_owner_ticket
    from app.core.rbac import normalize_role, permissions_for_role, role_label
    from app.services import rbac_assignment

    # 优先管理员分配；种子管理员号首次自动锁定为 admin；其余默认员工（不再自选身份）
    assigned = rbac_assignment.get_assigned_role(phone)
    if not assigned:
        assigned = rbac_assignment.ensure_bootstrap_admin(phone)
    if assigned:
        role_code = assigned
        locked = True
        source = "assigned"
    else:
        # .env 在项目根目录，uvicorn --reload 不监视它；登录前强制重载，避免旧缓存锁死为 employee
        from app.core.config import reload_settings

        settings = reload_settings()
        env = (settings.app_env or "").strip().lower()
        # 自选身份仅本地演示开关；生产与正式登录一律 employee，由管理员提升
        can_self_select = bool(settings.allow_self_select_roles) and env in {"development", "local"}
        role_code = normalize_role(role) if can_self_select else "employee"
        locked = False
        source = "self" if can_self_select else "default"

    # 小程序展示名：员工→小王专员；产品/销售/项目/部门经理→梁主管
    label = role_label(role_code)
    custom_name = (name or "").strip()
    if not custom_name:
        # 注册时填写的用户名优先作为展示名，其次回退到默认映射
        from app.services import account_service as _account_service

        custom_name = (_account_service.get_phone_account_name(phone) or "").strip()
    if custom_name:
        name = custom_name
    elif role_code == "employee":
        name = "小王专员"
    elif role_code == "dept_manager" or any(
        key in label for key in ("产品经理", "销售经理", "项目经理", "部门经理")
    ):
        name = "梁主管"
    else:
        name = f"用户{phone[-4:]}"
    owner_id = owner_id_for_phone(phone)
    ticket, expires_at = issue_owner_ticket(owner_id, role_code)
    rbac_assignment.record_login(phone, role_code)
    return LoginData(
        token=ticket,
        phone=phone,
        email="",
        name=name,
        owner_id=owner_id,
        ticket=ticket,
        expires_at=expires_at,
        role=role_code,
        role_label=role_label(role_code),
        permissions=permissions_for_role(role_code),
        role_locked=locked,
        role_source=source,
    )


async def send_login_code(phone: str) -> SendCodeData:
    from app.core.config import reload_settings

    addr = _norm_phone(phone)
    if not _PHONE_RE.match(addr):
        raise ValueError("手机号格式不正确")
    now = time.time()
    existing = _load_code(addr)
    if existing and now - existing.sent_at < SEND_COOLDOWN:
        left = int(SEND_COOLDOWN - (now - existing.sent_at))
        raise ValueError(f"发送过于频繁，请 {left} 秒后再试")

    # .env 热更新后可能仍命中旧缓存：未配置时强制重载一次再判断
    if not aliyun_sms.aliyun_sms_configured():
        reload_settings()
        aliyun_sms.clear_client_cache()

    echo = _should_echo_code()
    code = f"{secrets.randbelow(1_000_000):06d}"
    entry = _CodeEntry(code=code, expire_at=now + CODE_TTL, sent_at=now)

    if aliyun_sms.aliyun_sms_configured():
        try:
            aliyun_sms.send_sms_verify_code(
                phone=addr,
                code=code,
                valid_seconds=CODE_TTL,
                interval_seconds=SEND_COOLDOWN,
            )
        except aliyun_sms.AliyunSmsError as exc:
            msg = str(exc)
            if aliyun_sms.is_frequency_error(msg):
                raise ValueError("请求过于频繁，请等待 1 分钟后再获取验证码") from exc
            # 真实短信失败：直接返回错误，不再回显验证码
            raise ValueError(msg) from exc

        _save_code(addr, entry)
        return SendCodeData(
            phone=addr,
            expire_seconds=CODE_TTL,
            cooldown_seconds=SEND_COOLDOWN,
            # 真实短信：永不回显验证码，避免前端/浏览器自动回填
            demo_code=None,
            tip="验证码已发送到您的手机，请查收短信",
            delivered=True,
        )

    missing = aliyun_sms.missing_aliyun_sms_settings()
    if not echo:
        if (get_settings().app_env or "").strip().lower() == "production":
            raise ValueError("短信服务暂未就绪，请稍后重试或联系管理员")
        hint = "、".join(missing) if missing else "短信 SDK 或通道异常"
        raise ValueError(
            "短信服务不可用（" + hint + "）。本地请设置 AUTH_DEMO_ECHO_CODE=true"
        )
    if get_settings().app_env == "production":
        raise ValueError("生产环境必须配置阿里云短信认证")

    _save_code(addr, entry)
    tip = (
        "开发演示模式：短信通道不可用，验证码已在页面中回显"
        if aliyun_sms.aliyun_sms_configured()
        else (
            "开发演示模式：未配置阿里云（缺 "
            + "、".join(missing)
            + "），验证码已在页面中回显"
        )
    )
    return SendCodeData(
        phone=addr,
        expire_seconds=CODE_TTL,
        cooldown_seconds=SEND_COOLDOWN,
        demo_code=code,
        tip=tip,
        delivered=False,
    )


def consume_login_code(phone: str, code: str) -> str:
    """校验并消费短信验证码；成功返回规范化手机号，失败抛 ValueError。

    登录与注册共用同一套验证码（send-code 发送），一次验证码仅能使用一次。
    """
    addr = _norm_phone(phone)
    raw = (code or "").strip()
    entry = _load_code(addr)

    if not entry:
        raise ValueError("请先点击「获取验证码」")
    if time.time() > entry.expire_at:
        _delete_code(addr)
        raise ValueError("验证码已过期，请重新获取")
    if raw != entry.code:
        entry.attempts += 1
        if entry.attempts >= 5:
            _delete_code(addr)
            raise ValueError("验证码错误次数过多，请重新获取")
        _save_code(addr, entry)
        raise ValueError("验证码错误，请确认是否为最新短信中的验证码")

    _delete_code(addr)
    return addr


def verify_login_code(phone: str, code: str, role: str | None = None) -> LoginData:
    addr = consume_login_code(phone, code)
    return _issue_login(addr, role=role)


def register_phone_with_code(
    phone: str, code: str, password: str, name: str | None = None
) -> LoginData:
    """手机号验证码注册：先校验真实短信验证码，再建立手机号密码账号并登录。"""
    from app.core.rbac import ROLE_EMPLOYEE
    from app.services import account_service

    from app.services import rbac_assignment

    addr = consume_login_code(phone, code)
    account_service.register_phone_account(addr, password, role=ROLE_EMPLOYEE, name=name)
    # 注册用户默认「员工」身份并写入角色管理，保证系统设置-角色管理可见
    rbac_assignment.set_assigned_role(
        addr, ROLE_EMPLOYEE, assigned_by="self_register", source="registration"
    )
    return _issue_login(addr, role=ROLE_EMPLOYEE, name=name)


def verify_phone_account_login(phone: str, password: str) -> LoginData:
    """手机号 + 密码登录：校验账号密码后按 RBAC 分配签发登录态。"""
    from app.services import account_service

    account_service.verify_phone_login(phone, password)
    return _issue_login((phone or "").strip())


def verify_account_login(username: str, password: str) -> LoginData:
    """账密登录：校验账号，签发管理员票据登录态。"""
    from app.core.owner_ticket import issue_owner_ticket
    from app.core.rbac import permissions_for_role, role_label
    from app.services import account_service

    account = account_service.verify_login(username, password)
    oid = account["owner_id"]
    role_code = ROLE_ADMIN
    ticket, expires_at = issue_owner_ticket(oid, role_code)
    return LoginData(
        token=ticket,
        phone="",
        email="",
        name=str(account.get("username") or username),
        owner_id=oid,
        ticket=ticket,
        expires_at=expires_at,
        role=role_code,
        role_label=role_label(role_code),
        permissions=permissions_for_role(role_code),
        role_locked=True,
        role_source="assigned",
    )


def register_account(username: str, password: str) -> LoginData:
    """注册账号（注册即管理员），并直接签发登录态。"""
    from app.core.owner_ticket import issue_owner_ticket
    from app.core.rbac import permissions_for_role, role_label
    from app.services import account_service

    account = account_service.register(username, password)
    oid = account["owner_id"]
    role_code = ROLE_ADMIN
    ticket, expires_at = issue_owner_ticket(oid, role_code)
    return LoginData(
        token=ticket,
        phone="",
        email="",
        name=str(account.get("username") or username),
        owner_id=oid,
        ticket=ticket,
        expires_at=expires_at,
        role=role_code,
        role_label=role_label(role_code),
        permissions=permissions_for_role(role_code),
        role_locked=True,
        role_source="assigned",
    )
