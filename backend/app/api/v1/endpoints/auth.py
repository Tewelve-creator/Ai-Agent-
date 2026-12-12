"""认证 API：手机号验证码登录 + 身份票据 + 角色分配（体验 RBAC）。"""

from pydantic import BaseModel, Field, field_validator
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app.core.auth import get_demo_role, get_owner_id, new_owner_id, normalize_owner_id, require_perm
from app.core.config import get_settings
from app.core.owner_ticket import (
    inspect_owner_ticket,
    issue_owner_ticket,
    role_from_ticket,
    verify_owner_ticket,
)
from app.core.rate_limit import check_rate_limit
from app.core.rbac import has_permission, normalize_role, role_label
from app.schemas.common import ApiResponse
from app.services import profile_service, rbac_assignment
from app.services.aliyun_sms import AliyunSmsError
from app.services.auth_service import (
    LoginByCodeRequest,
    LoginData,
    SendCodeData,
    SendCodeRequest,
    register_account,
    register_phone_with_code,
    send_login_code,
    verify_account_login,
    verify_login_code,
    verify_phone_account_login,
)

router = APIRouter()


@router.post("/send-code", response_model=ApiResponse[SendCodeData], summary="发送登录验证码")
async def send_code(payload: SendCodeRequest, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    check_rate_limit(client_ip, "auth:send-code:ip")
    check_rate_limit(payload.phone, "auth:send-code:phone")
    check_rate_limit("all", "auth:send-code:global")
    try:
        data = await send_login_code(payload.phone)
    except (ValueError, AliyunSmsError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=data)


@router.post("/login", response_model=ApiResponse[LoginData], summary="手机号验证码登录")
async def login_by_code(payload: LoginByCodeRequest):
    try:
        data = verify_login_code(payload.phone, payload.code, role=payload.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=data)


class AccountCredentialRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=8, max_length=72)

    @field_validator("username")
    @classmethod
    def _user(cls, value: str) -> str:
        name = (value or "").strip()
        if not (3 <= len(name) <= 32):
            raise ValueError("用户名长度须为 3~32 个字符")
        return name


@router.post("/register", response_model=ApiResponse[LoginData], summary="注册账号（注册即管理员）")
async def register(body: AccountCredentialRequest):
    if get_settings().app_env == "production":
        raise HTTPException(status_code=403, detail="该入口未在生产环境开放，请联系管理员。")
    try:
        data = register_account(body.username, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=data)


@router.post(
    "/login-password",
    response_model=ApiResponse[LoginData],
    summary="用户名+密码登录（兼容旧账号）",
)
async def login_by_password(body: AccountCredentialRequest):
    try:
        data = verify_account_login(body.username, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=data)


class PhoneCredentialRequest(BaseModel):
    phone: str = Field(..., min_length=11, max_length=11)
    password: str = Field(..., min_length=8, max_length=72)

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str) -> str:
        phone = (value or "").strip()
        if not phone.isdigit() or len(phone) != 11 or not phone.startswith("1"):
            raise ValueError("手机号格式不正确")
        return phone


class PhoneRegisterRequest(PhoneCredentialRequest):
    code: str = Field(..., min_length=4, max_length=8)
    name: str = Field(..., min_length=2, max_length=20, description="用户名（注册时填写）")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        display = (value or "").strip()
        if not (2 <= len(display) <= 20):
            raise ValueError("用户名长度须为 2~20 个字符")
        return display


@router.post(
    "/register-phone",
    response_model=ApiResponse[LoginData],
    summary="手机号+短信验证码注册（真实短信）",
)
async def register_phone(body: PhoneRegisterRequest):
    try:
        data = register_phone_with_code(body.phone, body.code, body.password, body.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=data)


@router.post(
    "/login-phone",
    response_model=ApiResponse[LoginData],
    summary="手机号+密码登录",
)
async def login_by_phone(body: PhoneCredentialRequest):
    try:
        data = verify_phone_account_login(body.phone, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=data)


@router.get("/assigned-role", summary="查询手机号是否已被管理员分配角色")
async def lookup_assigned_role(phone: str = Query(..., min_length=11, max_length=11)):
    role = rbac_assignment.get_assigned_role(phone)
    if not role:
        return ApiResponse(
            data={"phone": phone, "role": None, "role_label": None, "role_locked": False}
        )
    from app.core.rbac import role_label

    return ApiResponse(
        data={
            "phone": phone,
            "role": role,
            "role_label": role_label(role),
            "role_locked": True,
        }
    )


@router.get("/session", summary="当前登录会话应持有的角色（用于前端检测职位变更）")
async def current_session(
    x_owner_id: str | None = Header(default=None, alias="X-Owner-Id"),
    x_owner_ticket: str | None = Header(default=None, alias="X-Owner-Ticket"),
    client_role: str | None = Query(
        None, description="前端本地缓存的角色，用于判断是否 mismatch"
    ),
):
    """返回「当前会话 UI 应展示」的角色，供前端与本地缓存对比。

    角色变更会 bump 票据版本。此时旧票对其它接口为 401，但本接口仍返回
    mismatch=true + 新角色文案，以便前端弹出「职位已变更，请重新登录」。
    """
    owner_id = normalize_owner_id(x_owner_id)
    check_rate_limit(owner_id, "auth:session")

    status = inspect_owner_ticket(owner_id, x_owner_ticket)
    if status == "invalid":
        raise HTTPException(status_code=401, detail="身份票据无效或已过期，请刷新后重试")

    assigned = rbac_assignment.get_assigned_role_for_owner_id(owner_id)
    settings = get_settings()
    env = (settings.app_env or "").strip().lower()
    can_self_select = bool(settings.allow_self_select_roles) and env in {
        "development",
        "local",
    }
    local = normalize_role(client_role) if client_role else None

    # 票已被角色变更吊销：强制 mismatch，引导重登拿新票
    if status == "revoked":
        expected = normalize_role(assigned) if assigned else "employee"
        return ApiResponse(
            data={
                "role": expected,
                "role_label": role_label(expected),
                "role_locked": assigned is not None,
                "mismatch": True,
                "revoked": True,
            }
        )

    ticket_role = role_from_ticket(owner_id, x_owner_ticket)
    ticket_n = normalize_role(ticket_role) if ticket_role else None

    if assigned:
        expected = normalize_role(assigned)
        locked = True
        mismatch = bool(local) and local != expected
    elif can_self_select:
        expected = normalize_role(ticket_role or "employee")
        locked = False
        mismatch = bool(local) and local != expected
    else:
        expected = "employee"
        locked = False
        mismatch = bool(local) and local != "employee" and ticket_n is not None and ticket_n != "employee"

    return ApiResponse(
        data={
            "role": expected,
            "role_label": role_label(expected),
            "role_locked": locked,
            "mismatch": mismatch,
            "revoked": False,
        }
    )


class ProfileUpdateRequest(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=32)
    email: str | None = Field(None, max_length=64)
    contact_phone: str | None = Field(None, max_length=11)


@router.get("/profile", summary="当前登录用户的个人资料")
async def get_my_profile(
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    try:
        data = profile_service.get_profile(owner_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    data.update(profile_service.role_view(role))
    return ApiResponse(data=data)


@router.put("/profile", summary="更新当前登录用户的个人资料")
async def update_my_profile(
    payload: ProfileUpdateRequest,
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    patch = payload.model_dump(exclude_none=True)
    try:
        data = profile_service.update_profile(owner_id, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    data.update(profile_service.role_view(role))
    return ApiResponse(message="个人资料已更新", data=data)


@router.get("/roles", summary="角色目录")
async def list_role_catalog():
    return ApiResponse(data=rbac_assignment.role_catalog())


@router.get("/users", summary="用户与角色列表（管理员）")
async def list_rbac_users(role: str = Depends(require_perm("admin:roles"))):
    _ = role
    return ApiResponse(data={"items": rbac_assignment.list_users()})


class AssignRoleRequest(BaseModel):
    phone: str = Field(..., min_length=11, max_length=11)
    role: str | None = Field(
        None, description="employee|dept_manager|hr|finance|admin；空则清除锁定"
    )

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str) -> str:
        phone = (value or "").strip()
        if not phone.isdigit() or len(phone) != 11 or not phone.startswith("1"):
            raise ValueError("手机号格式不正确")
        return phone


@router.put("/users/role", summary="分配或清除用户角色（管理员）")
async def assign_user_role(
    payload: AssignRoleRequest,
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    if not has_permission(role, "admin:roles") and not has_permission(role, "*"):
        raise HTTPException(status_code=403, detail="需要管理员角色管理权限")
    try:
        data = rbac_assignment.set_assigned_role(
            payload.phone, payload.role, assigned_by=owner_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(message="ok", data=data)


@router.post("/ticket")
async def create_ticket():
    if get_settings().app_env == "production":
        raise HTTPException(status_code=403, detail="该入口未在生产环境开放，请联系管理员。")
    check_rate_limit("anonymous", "auth:ticket")
    owner_id = new_owner_id()
    # 匿名票仅 employee，提权必须走登录重新签发
    ticket, expires_at = issue_owner_ticket(owner_id, "employee")
    return {
        "code": 0,
        "message": "ok",
        "data": {"owner_id": owner_id, "ticket": ticket, "expires_at": expires_at},
    }


class DemoSessionRequest(BaseModel):
    account_key: str = Field("staff", description="boss | staff")


@router.post("/demo-session", summary="小程序演示账号登录（王主管/小李，稳定 owner）")
async def create_demo_session(body: DemoSessionRequest):
    if get_settings().app_env == "production":
        raise HTTPException(status_code=403, detail="该入口未在生产环境开放，请联系管理员。")
    from app.core.auth import demo_account_meta, owner_id_for_demo_account

    key = (body.account_key or "staff").strip().lower()
    if key not in {"boss", "staff"}:
        raise HTTPException(status_code=400, detail="account_key 须为 boss 或 staff")
    check_rate_limit(f"demo:{key}", "auth:demo-session")
    meta = demo_account_meta(key)
    owner_id = owner_id_for_demo_account(key)
    # 票内写入 RBAC 角色（boss→部门经理，staff→员工），否则默认 employee 且旧票无 workflow 权限
    rbac_role = "dept_manager" if key == "boss" else "employee"
    ticket, expires_at = issue_owner_ticket(owner_id, rbac_role)
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "owner_id": owner_id,
            "ticket": ticket,
            "expires_at": expires_at,
            "rbac_role": rbac_role,
            **meta,
        },
    }


class RefreshRequest(BaseModel):
    owner_id: str
    ticket: str


@router.post("/refresh")
async def refresh_ticket(body: RefreshRequest):
    check_rate_limit(body.owner_id, "auth:refresh")
    owner_id = normalize_owner_id(body.owner_id)
    if not verify_owner_ticket(owner_id, body.ticket):
        raise HTTPException(status_code=401, detail="身份票据无效或已过期，请刷新后重试")

    # 按当前绑定重签：解绑后降为 employee，禁止靠 refresh 保住旧高权
    assigned = rbac_assignment.get_assigned_role_for_owner_id(owner_id)
    settings = get_settings()
    env = (settings.app_env or "").strip().lower()
    can_self_select = bool(settings.allow_self_select_roles) and env in {
        "development",
        "local",
    }
    if assigned:
        role = normalize_role(assigned)
    elif can_self_select:
        role = role_from_ticket(owner_id, body.ticket) or "employee"
    else:
        role = "employee"

    ticket, expires_at = issue_owner_ticket(owner_id, role)
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "owner_id": owner_id,
            "ticket": ticket,
            "expires_at": expires_at,
            "role": role,
        },
    }
