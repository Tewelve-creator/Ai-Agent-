"""组织部门 / 成员管理 API。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_demo_role, get_owner_id, require_perm
from app.db.session import get_db
from app.schemas.common import ApiResponse
from app.services.org_department_service import OrgDepartmentService
from app.services.team_identity import can_see_raw_owner_id, redact_team_rows

router = APIRouter()


class DepartmentCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    code: str = Field(..., min_length=2, max_length=64)
    enabled: bool = True


class DepartmentUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    code: str | None = Field(default=None, min_length=2, max_length=64)
    enabled: bool | None = None


class MemberIn(BaseModel):
    phone: str = Field(..., min_length=11, max_length=11, pattern=r"^1[3-9]\d{9}$")
    is_manager: bool = False


class MembersReplaceIn(BaseModel):
    members: list[MemberIn] = Field(default_factory=list, max_length=500)
    confirm_empty: bool = False


@router.get("/departments", response_model=ApiResponse[list], summary="部门列表")
async def list_departments(
    db: AsyncSession = Depends(get_db),
    _: str = Depends(require_perm("admin:roles")),
):
    rows = await OrgDepartmentService(db).list_departments()
    return ApiResponse(data=rows)


@router.post("/departments", response_model=ApiResponse[dict], summary="创建部门")
async def create_department(
    body: DepartmentCreateIn,
    db: AsyncSession = Depends(get_db),
    _: str = Depends(require_perm("admin:roles")),
):
    try:
        row = await OrgDepartmentService(db).create_department(
            name=body.name, code=body.code, enabled=body.enabled
        )
    except ValueError as exc:
        code = str(exc)
        msg = {
            "invalid_name": "部门名称无效",
            "invalid_code": "部门编码须为 2–64 位字母数字_- ",
            "duplicate_code": "部门编码已存在",
        }.get(code, "创建失败")
        raise HTTPException(status_code=400, detail=msg) from exc
    return ApiResponse(data=row)


@router.patch("/departments/{department_id}", response_model=ApiResponse[dict], summary="更新部门")
async def update_department(
    department_id: str,
    body: DepartmentUpdateIn,
    db: AsyncSession = Depends(get_db),
    _: str = Depends(require_perm("admin:roles")),
):
    try:
        row = await OrgDepartmentService(db).update_department(
            department_id, name=body.name, code=body.code, enabled=body.enabled
        )
    except ValueError as exc:
        code = str(exc)
        if code == "not_found":
            raise HTTPException(status_code=404, detail="部门不存在") from exc
        msg = {
            "invalid_name": "部门名称无效",
            "invalid_code": "部门编码无效",
            "duplicate_code": "部门编码已存在",
        }.get(code, "更新失败")
        raise HTTPException(status_code=400, detail=msg) from exc
    return ApiResponse(data=row)


@router.get(
    "/departments/{department_id}/members",
    response_model=ApiResponse[list],
    summary="部门成员列表",
)
async def list_members(
    department_id: str,
    db: AsyncSession = Depends(get_db),
    _: str = Depends(require_perm("admin:roles")),
):
    svc = OrgDepartmentService(db)
    if not await svc.get_department(department_id):
        raise HTTPException(status_code=404, detail="部门不存在")
    return ApiResponse(data=await svc.list_members(department_id, full_phone=True))


@router.put(
    "/departments/{department_id}/members",
    response_model=ApiResponse[dict],
    summary="替换部门成员",
)
async def replace_members(
    department_id: str,
    body: MembersReplaceIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    _: str = Depends(require_perm("admin:roles")),
):
    try:
        result = await OrgDepartmentService(db).replace_members(
            department_id,
            [m.model_dump() for m in body.members],
            confirm_empty=body.confirm_empty,
            actor_owner_id=owner_id,
        )
    except ValueError as exc:
        code = str(exc)
        if code == "not_found":
            raise HTTPException(status_code=404, detail="部门不存在") from exc
        msg = {
            "invalid_phone": "手机号须为 11 位有效号段",
            "duplicate_phone_in_payload": "提交列表中存在重复手机号",
            "phone_conflict": "手机号归属冲突，请刷新后重试（可能被其他部门同时占用）",
            "members_too_many": "单次最多 500 名成员",
            "confirm_empty_required": "清空部门成员需传 confirm_empty=true",
        }.get(code, "保存失败")
        raise HTTPException(status_code=400, detail=msg) from exc
    warnings = result.get("role_sync_warnings") or []
    message = "ok"
    if warnings:
        message = f"成员已保存，{len(warnings)} 条角色联动需留意"
    return ApiResponse(code=0, message=message, data=result)


@router.get("/me/department", response_model=ApiResponse[dict], summary="我的部门与成员摘要")
async def me_department(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    data = await OrgDepartmentService(db).me_department(owner_id, role=role)
    scope_key = (data.get("department") or {}).get("id") or "org"
    # 非 HR/admin：成员列表脱敏，去掉可撞号的 owner_id
    if data.get("members") and not can_see_raw_owner_id(role):
        data["members"] = redact_team_rows(data["members"], role=role, scope_key=scope_key)
    return ApiResponse(data=data)
