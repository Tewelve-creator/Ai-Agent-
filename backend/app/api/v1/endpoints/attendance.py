"""Attendance API：打卡 / 生物认证 / 查询 / 班次。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_demo_role, get_owner_id, normalize_owner_id, require_perm
from app.core.rate_limit import acquire_inflight, check_rate_limit, release_inflight
from app.db.session import get_db
from app.schemas.attendance import (
    AppealCreateIn,
    AppealOut,
    AppealReviewIn,
    AttendanceSettingsOut,
    AttendanceSettingsUpdateIn,
    AuditOut,
    BiometricStatusOut,
    DailyOut,
    EventOut,
    MakeupCreateIn,
    MakeupOut,
    MakeupReviewIn,
    PunchResultOut,
    RecordOut,
    ShiftOut,
    ShiftUpdateIn,
    SiteCreateIn,
    SiteOut,
    SiteUpdateIn,
    SummaryOut,
    TodayOut,
    UserShiftDefaultClearOut,
    UserShiftDefaultIn,
    UserShiftDefaultOut,
)
from app.schemas.common import ApiResponse, TaskResult
from app.services.attendance_facade import AttendanceFacade
from app.services.attendance_query_service import AttendanceQueryService
from app.services.attendance_scope import resolve_scope
from app.services.attendance_security import (
    assert_capture_source,
    assert_image_magic,
    resolve_image_bytes,
    sanitize_device_info,
)
from app.services.attendance_service import AttendanceService

logger = logging.getLogger("app.api.attendance")
router = APIRouter()


def _resolved_scope(scope: str, role: str):
    return resolve_scope(role, scope)

@router.get("/biometric/status", response_model=ApiResponse[BiometricStatusOut], summary="人脸录入状态")
async def biometric_status(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "attendance:query")
    data = await AttendanceService(db, owner_id).biometric_status()
    return ApiResponse(data=BiometricStatusOut(**data))


@router.post("/biometric/enroll", response_model=ApiResponse[dict], summary="录入/更新人脸")
async def biometric_enroll(
    file: UploadFile | None = File(None),
    image_base64: str | None = Form(None),
    device_info: str | None = Form(None),
    capture_source: str | None = Form("camera"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "attendance:enroll")
    assert_capture_source(capture_source, required=True)
    acquire_inflight(owner_id, "attendance:enroll")
    try:
        raw = await resolve_image_bytes(file, image_base64, required=True)
        assert raw is not None
        assert_image_magic(raw)
        device = sanitize_device_info(device_info)
        device["capture_source"] = "camera"
        data = await AttendanceService(db, owner_id).enroll_face(raw, device_info=device)
    except HTTPException:
        raise
    except ValueError as exc:
        code = str(exc) or "quality_fail"
        detail = {
            "multi_face": "检测到多张人脸，请保证画面中只有本人后再提交",
            "no_face": "未检测到人脸，请正对镜头、光线充足后重拍",
            "too_dark": "光线过暗，请到明亮处正对镜头重拍",
            "quality_fail": "人脸不够清晰，请靠近镜头、摘掉遮挡后重拍",
            "model_missing": "人脸识别服务未就绪（缺少 OpenCV/模型），请用 backend/.venv 重启后端或联系管理员",
            "enroll_conflict": "录入冲突，请稍后重试",
            "storage_fail": "人脸存储失败，请稍后重试",
        }.get(code, "录入未通过，请重拍后重试")
        raise HTTPException(status_code=400, detail=detail) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("enroll failed")
        raise HTTPException(status_code=500, detail="录入失败，请稍后重试") from exc
    finally:
        release_inflight(owner_id, "attendance:enroll")
    return ApiResponse(message="enrolled", data=data)


@router.post("/punch", response_model=ApiResponse[PunchResultOut], summary="打卡")
async def punch(
    type: str = Form("in"),
    lat: float | None = Form(None),
    lng: float | None = Form(None),
    client: str = Form("miniprogram"),
    device_info: str | None = Form(None),
    capture_source: str | None = Form(None),
    file: UploadFile | None = File(None),
    image_base64: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "attendance:punch")
    acquire_inflight(owner_id, "attendance:punch")
    try:
        from app.core.config import get_settings

        require_bio = bool(getattr(get_settings(), "attendance_require_biometric", True))
        if require_bio:
            assert_capture_source(capture_source, required=True)

        image_bytes = await resolve_image_bytes(
            file, image_base64, required=False
        )
        if image_bytes:
            assert_image_magic(image_bytes)

        device = sanitize_device_info(device_info)
        if capture_source:
            device["capture_source"] = (capture_source or "").strip().lower()

        result = await AttendanceService(db, owner_id).punch(
            punch_type=type,
            lat=lat,
            lng=lng,
            image_bytes=image_bytes,
            device_info=device,
            client=client,
        )
        if not result.get("ok"):
            code = result.get("reason_code") or ""
            soft = {
                "face_mismatch": "核验未通过：请正对镜头、光线充足后重拍；本人仍失败请重新录入人脸",
                "not_enrolled": "请先完成人脸录入",
                "quality_fail": "人脸不够清晰，请靠近镜头、提高亮度后重拍",
                "too_dark": "画面过暗或未拍到脸，请面向光源、正对镜头后重拍",
                "no_face": "未检测到人脸，请正对镜头重拍",
                "feature_stale": "人脸特征已升级，请重新录入后再打卡",
                "model_missing": "人脸识别模型未就绪，请联系管理员部署 backend/models 下的 SFace 模型",
                "not_workday": "今日非工作日，无需打卡",
                "outside_punch_window": result.get("message") or "不在打卡时间窗口内",
                "missing_check_in": "请先完成上班打卡",
                "calc_conflict": "日汇总冲突，请稍后重试",
                "shift_unavailable": "班次未配置，请联系管理员",
                "rules_invalid": "考勤规则配置无效，请联系管理员",
                "rules_disabled": "考勤规则未启用",
            }
            if code in soft:
                result = {**result, "message": soft[code]}
    finally:
        release_inflight(owner_id, "attendance:punch")

    return ApiResponse(message=result.get("message") or "ok", data=PunchResultOut(**result))


@router.get("/settings", response_model=ApiResponse[AttendanceSettingsOut], summary="考勤规则")
async def attendance_settings(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "attendance:query")
    data = await AttendanceQueryService(db, owner_id).settings()
    return ApiResponse(data=AttendanceSettingsOut(**data))


@router.put(
    "/settings",
    response_model=ApiResponse[AttendanceSettingsOut],
    summary="更新考勤规则（需 attendance:admin）",
)
async def update_attendance_settings(
    body: AttendanceSettingsUpdateIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    _role: str = Depends(require_perm("attendance:admin")),
):
    from app.services.attendance_admin_service import AttendanceAdminService

    check_rate_limit(owner_id, "attendance:admin")
    data = await AttendanceAdminService(db).update_settings(body.model_dump(exclude_none=True))
    return ApiResponse(data=AttendanceSettingsOut(**data))


@router.get("/shifts", response_model=ApiResponse[list[ShiftOut]], summary="班次列表")
async def list_shifts(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "attendance:query")
    items = await AttendanceQueryService(db, owner_id).list_shifts()
    return ApiResponse(data=[ShiftOut(**x) for x in items])


@router.put(
    "/shifts/{shift_id}",
    response_model=ApiResponse[ShiftOut],
    summary="更新班次（需 attendance:admin）",
)
async def update_shift(
    shift_id: str,
    body: ShiftUpdateIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    _role: str = Depends(require_perm("attendance:admin")),
):
    from app.services.attendance_admin_service import AttendanceAdminService

    check_rate_limit(owner_id, "attendance:admin")
    try:
        data = await AttendanceAdminService(db).update_shift(
            shift_id, body.model_dump(exclude_none=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="班次不存在") from exc
    return ApiResponse(data=ShiftOut(**data))


@router.get("/sites", response_model=ApiResponse[list[SiteOut]], summary="围栏地点列表")
async def list_sites(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    from app.core.rbac import has_permission
    from app.services.attendance_admin_service import AttendanceAdminService

    check_rate_limit(owner_id, "attendance:query")
    include_disabled = has_permission(role, "attendance:admin")
    items = await AttendanceAdminService(db).list_sites(include_disabled=include_disabled)
    return ApiResponse(data=[SiteOut(**x) for x in items])


@router.post(
    "/sites",
    response_model=ApiResponse[SiteOut],
    summary="新增围栏地点（需 attendance:admin）",
)
async def create_site(
    body: SiteCreateIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    _role: str = Depends(require_perm("attendance:admin")),
):
    from app.services.attendance_admin_service import AttendanceAdminService

    check_rate_limit(owner_id, "attendance:admin")
    data = await AttendanceAdminService(db).create_site(body.model_dump())
    return ApiResponse(data=SiteOut(**data))


@router.put(
    "/sites/{site_id}",
    response_model=ApiResponse[SiteOut],
    summary="更新围栏地点（需 attendance:admin）",
)
async def update_site(
    site_id: str,
    body: SiteUpdateIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    _role: str = Depends(require_perm("attendance:admin")),
):
    from app.services.attendance_admin_service import AttendanceAdminService

    check_rate_limit(owner_id, "attendance:admin")
    try:
        data = await AttendanceAdminService(db).update_site(
            site_id, body.model_dump(exclude_none=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="地点不存在") from exc
    return ApiResponse(data=SiteOut(**data))


def _resolve_shift_target(*, phone: str | None, owner_id_body: str | None) -> tuple[str, str | None]:
    """返回 (target_owner_id, phone_or_none)。"""
    from app.core.auth import owner_id_for_phone

    phone_norm = (phone or "").strip()
    if phone_norm:
        if not (phone_norm.isdigit() and len(phone_norm) == 11 and phone_norm.startswith("1")):
            raise HTTPException(status_code=400, detail="手机号须为 11 位有效号段")
        return owner_id_for_phone(phone_norm), phone_norm
    if owner_id_body:
        return normalize_owner_id(owner_id_body), None
    raise HTTPException(status_code=400, detail="请填写员工手机号")


@router.get(
    "/shift-defaults",
    response_model=ApiResponse[list[UserShiftDefaultOut]],
    summary="员工默认班次列表（需 attendance:admin）",
)
async def list_shift_defaults(
    limit: int = Query(100, ge=1, le=500),
    mode: str = Query("current", description="current=每人当前/待生效一行；history=原始历史行"),
    as_of: str | None = Query(None, description="判定「当前」的基准日 YYYY-MM-DD，默认今天"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    _role: str = Depends(require_perm("attendance:admin")),
):
    check_rate_limit(owner_id, "attendance:query")
    try:
        items = await AttendanceService(db, owner_id).list_default_shifts(
            limit=limit, as_of=as_of, mode=mode
        )
    except ValueError as exc:
        code = str(exc) or "invalid"
        detail = {
            "invalid_date": "基准日格式须为 YYYY-MM-DD",
            "invalid_list_mode": "mode 仅支持 current 或 history",
        }.get(code, "列表参数无效")
        raise HTTPException(status_code=400, detail=detail) from exc
    return ApiResponse(data=[UserShiftDefaultOut(**x) for x in items])


@router.put(
    "/shift-default",
    response_model=ApiResponse[UserShiftDefaultOut],
    summary="设置默认班次（需 attendance:admin）",
)
async def put_shift_default(
    body: UserShiftDefaultIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    _role: str = Depends(require_perm("attendance:admin")),
):
    check_rate_limit(owner_id, "attendance:shift_default")
    acquire_inflight(owner_id, "attendance:shift_default")
    try:
        target, phone = _resolve_shift_target(phone=body.phone, owner_id_body=body.owner_id)
        try:
            data = await AttendanceService(db, target).set_default_shift(
                shift_id=body.shift_id,
                effective_from=body.effective_from,
                actor_id=owner_id,
            )
        except ValueError as exc:
            code = str(exc) or "invalid_shift"
            detail = {
                "invalid_shift": "无效班次",
                "invalid_date": "生效日格式须为 YYYY-MM-DD",
                "effective_from_out_of_range": "生效日超出允许范围（±365天）",
                "effective_from_backdate_denied": "不允许回填生效日",
                "shift_default_conflict": "班次设置冲突，请重试",
                "shift_unavailable": "班次未配置",
                "target_not_org_member": "该手机号不在组织成员中，请先在组织架构添加后再设班次",
            }.get(code, "班次设置失败")
            raise HTTPException(status_code=400, detail=detail) from exc
        if phone and not data.get("phone"):
            data = {**data, "phone": phone}
        return ApiResponse(data=UserShiftDefaultOut(**data))
    finally:
        release_inflight(owner_id, "attendance:shift_default")


@router.delete(
    "/shift-default",
    response_model=ApiResponse[UserShiftDefaultClearOut],
    summary="清除员工默认班次（恢复隐式标准班，需 attendance:admin）",
)
async def delete_shift_default(
    phone: str | None = Query(None, description="员工手机号"),
    target_owner_id: str | None = Query(None, alias="owner_id", description="员工 owner_id（无手机号时）"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    _role: str = Depends(require_perm("attendance:admin")),
):
    check_rate_limit(owner_id, "attendance:shift_default")
    acquire_inflight(owner_id, "attendance:shift_default")
    try:
        target, phone_norm = _resolve_shift_target(phone=phone, owner_id_body=target_owner_id)
        try:
            data = await AttendanceService(db, target).clear_default_shifts(actor_id=owner_id)
        except ValueError as exc:
            code = str(exc) or "invalid"
            detail = {
                "target_not_org_member": "该手机号不在组织成员中，无法清除",
            }.get(code, "清除失败")
            raise HTTPException(status_code=400, detail=detail) from exc
        if phone_norm and not data.get("phone"):
            data = {**data, "phone": phone_norm}
        return ApiResponse(data=UserShiftDefaultClearOut(**data))
    finally:
        release_inflight(owner_id, "attendance:shift_default")


@router.get("/today", response_model=ApiResponse[TodayOut], summary="今日打卡状态")
async def today(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "attendance:query")
    data = await AttendanceQueryService(db, owner_id).today()
    rules = data.get("rules")
    if isinstance(rules, dict):
        data = {
            **data,
            "rules": AttendanceSettingsOut(
                **{k: v for k, v in rules.items() if k in AttendanceSettingsOut.model_fields}
            ),
        }
    return ApiResponse(data=TodayOut(**data))


@router.get("/team/today", response_model=ApiResponse[dict], summary="本部门团队今日打卡名单")
async def team_today(
    day: str | None = Query(None, description="YYYY-MM-DD，默认今天；近 90 天内"),
    department_id: str | None = Query(None, description="HR/admin 可选指定部门；经理忽略"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
    _: str = Depends(require_perm("attendance:team")),
):
    check_rate_limit(owner_id, "attendance:query")
    facade = AttendanceFacade(db, owner_id, role=role)
    payload = await facade.team_today(day=day, department_id=department_id)
    data = payload.get("data") or {}
    if data.get("status") == "error":
        raise HTTPException(status_code=400, detail=payload.get("summary") or "日期参数无效")
    return ApiResponse(data=data)


@router.get("/daily", response_model=ApiResponse[list[DailyOut]], summary="日汇总列表")
async def list_daily(
    day: str | None = Query(None, description="YYYY-MM-DD"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    scope: str = Query("self", description="self|team|org 或 SELF|TEAM|ORG"),
    limit: int = Query(100, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    check_rate_limit(owner_id, "attendance:query")
    from app.services.attendance_scope import require_cross_owner_data, scope_is_cross_owner
    from app.services.org_department_service import OrgDepartmentService
    from app.services.team_identity import redact_team_rows

    resolved = _resolved_scope(scope, role)
    owner_ids = None
    if scope_is_cross_owner(resolved):
        require_cross_owner_data(role)
        owner_ids, _, _ = await OrgDepartmentService(db).resolve_visible_owner_ids(
            viewer_owner_id=owner_id, role=role
        )
    try:
        items = await AttendanceQueryService(db, owner_id).get_daily(
            day=day,
            date_from=date_from,
            date_to=date_to,
            scope=resolved,
            owner_ids=owner_ids,
            limit=limit,
        )
    except ValueError as exc:
        code = str(exc) or "invalid_date"
        detail = "日期区间无效（from 不能晚于 to）" if code == "invalid_date_range" else "日期参数无效，须为 YYYY-MM-DD"
        raise HTTPException(status_code=400, detail=detail) from exc
    items = redact_team_rows(items, role=role)
    return ApiResponse(data=[DailyOut(**x) for x in items])


@router.get("/summary", response_model=ApiResponse[SummaryOut], summary="今日+本月汇总")
async def summary(
    month: str | None = Query(None, description="YYYY-MM"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "attendance:query")
    try:
        data = await AttendanceQueryService(db, owner_id).get_summary(month=month)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="月份参数无效，须为 YYYY-MM") from exc
    return ApiResponse(
        data=SummaryOut(
            today=DailyOut(**data["today"]),
            month=data["month"],
        )
    )


@router.get("/records", response_model=ApiResponse[list[RecordOut]], summary="成功打卡记录")
async def records(
    today_only: bool = Query(False),
    scope: str = Query("self", description="self|team|org"),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    check_rate_limit(owner_id, "attendance:query")
    from app.services.attendance_scope import require_cross_owner_data, scope_is_cross_owner
    from app.services.org_department_service import OrgDepartmentService

    resolved = _resolved_scope(scope, role)
    owner_ids = None
    if scope_is_cross_owner(resolved):
        require_cross_owner_data(role)
        owner_ids, _, _ = await OrgDepartmentService(db).resolve_visible_owner_ids(
            viewer_owner_id=owner_id, role=role
        )
    items = await AttendanceQueryService(db, owner_id).records(
        today_only=today_only,
        scope=resolved,
        owner_ids=owner_ids,
        limit=limit,
    )
    # 跨人流水去掉精确坐标
    if scope_is_cross_owner(resolved):
        for it in items:
            it["lat"] = 0.0
            it["lng"] = 0.0
            it["device_info"] = {}
    return ApiResponse(data=[RecordOut(**x) for x in items])


@router.get("/events", response_model=ApiResponse[list[EventOut]], summary="失败/过程事件")
async def list_events(
    scope: str = Query("self"),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    check_rate_limit(owner_id, "attendance:query")
    from app.services.attendance_scope import require_cross_owner_review, scope_is_cross_owner
    from app.services.org_department_service import OrgDepartmentService

    resolved = _resolved_scope(scope, role)
    owner_ids = None
    if scope_is_cross_owner(resolved):
        require_cross_owner_review(role)
        owner_ids, _, _ = await OrgDepartmentService(db).resolve_visible_owner_ids(
            viewer_owner_id=owner_id, role=role
        )
    items = await AttendanceQueryService(db, owner_id).events(
        scope=resolved, owner_ids=owner_ids, limit=limit
    )
    return ApiResponse(data=[EventOut(**x) for x in items])


@router.get("/audit", response_model=ApiResponse[list[AuditOut]], summary="审计日志")
async def list_audit(
    scope: str = Query("self"),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    check_rate_limit(owner_id, "attendance:query")
    from app.services.attendance_scope import require_cross_owner_review, scope_is_cross_owner
    from app.services.org_department_service import OrgDepartmentService

    resolved = _resolved_scope(scope, role)
    owner_ids = None
    if scope_is_cross_owner(resolved):
        require_cross_owner_review(role)
        owner_ids, _, _ = await OrgDepartmentService(db).resolve_visible_owner_ids(
            viewer_owner_id=owner_id, role=role
        )
    items = await AttendanceQueryService(db, owner_id).audit(
        scope=resolved, owner_ids=owner_ids, limit=limit
    )
    return ApiResponse(data=[AuditOut(**x) for x in items])


@router.post("/agent", response_model=TaskResult, summary="Attendance Agent（经 Facade）")
async def attendance_agent(
    body: dict,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
    _perm: str = Depends(require_perm("agent:attendance")),
):
    check_rate_limit(owner_id, "attendance:query")
    from uuid import uuid4

    facade = AttendanceFacade(db, owner_id, role=role)
    payload = await facade.handle_agent_action(
        action=(body or {}).get("action"),
        month=(body or {}).get("month"),
        day=(body or {}).get("day"),
        scope=(body or {}).get("scope"),
        question=(body or {}).get("question") or (body or {}).get("message"),
        punch_type=(body or {}).get("punch_type"),
        reason=(body or {}).get("reason"),
        confirm=bool((body or {}).get("confirm")),
    )
    return TaskResult(
        task_id=str(uuid4()),
        agent="attendance_agent",
        status="done",
        output=payload,
        next_action="open_attendance",
    )


@router.post("/makeup", response_model=ApiResponse[MakeupOut], summary="提交补卡申请")
async def create_makeup(
    body: MakeupCreateIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
    _perm: str = Depends(require_perm("attendance:self")),
):
    check_rate_limit(owner_id, "attendance:query")
    acquire_inflight(owner_id, "attendance:makeup")
    try:
        facade = AttendanceFacade(db, owner_id, role=role)
        payload = await facade.create_makeup(
            work_day=body.work_day,
            punch_type=body.punch_type,
            reason=body.reason,
            punch_time=body.punch_time,
        )
        data = payload.get("data") or {}
        if data.get("status") == "error":
            code = data.get("code") or ""
            status = 409 if code in ("duplicate_pending", "duplicate_approved", "already_punched") else 400
            raise HTTPException(status_code=status, detail=payload.get("summary") or "补卡失败")
        return ApiResponse(message=payload.get("summary") or "ok", data=MakeupOut(**data))
    finally:
        release_inflight(owner_id, "attendance:makeup")


@router.get("/makeup", response_model=ApiResponse[list[MakeupOut]], summary="补卡列表")
async def list_makeup(
    scope: str = Query("self"),
    status: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    check_rate_limit(owner_id, "attendance:query")
    facade = AttendanceFacade(db, owner_id, role=role)
    payload = await facade.list_makeup(scope=scope, status=status)
    items = (payload.get("data") or {}).get("items") or []
    return ApiResponse(data=[MakeupOut(**x) for x in items])


@router.post("/makeup/{request_id}/review", response_model=ApiResponse[MakeupOut], summary="审核补卡")
async def review_makeup(
    request_id: str,
    body: MakeupReviewIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
    _perm: str = Depends(require_perm("attendance:review")),
):
    check_rate_limit(owner_id, "attendance:query")
    acquire_inflight(owner_id, f"attendance:makeup_review:{request_id}")
    try:
        facade = AttendanceFacade(db, owner_id, role=role)
        payload = await facade.review_makeup(
            request_id=request_id, approve=body.approve, comment=body.comment
        )
        data = payload.get("data") or {}
        if data.get("status") == "error":
            code = data.get("code") or ""
            status = {
                "not_found": 404,
                "already_reviewed": 409,
                "self_review_denied": 403,
                "apply_conflict": 409,
            }.get(code, 400)
            raise HTTPException(status_code=status, detail=payload.get("summary") or "审核失败")
        return ApiResponse(message=payload.get("summary") or "ok", data=MakeupOut(**data))
    finally:
        release_inflight(owner_id, f"attendance:makeup_review:{request_id}")


@router.delete("/makeup/{request_id}", summary="管理员删除自己的补卡申请")
async def delete_makeup(
    request_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
    _perm: str = Depends(require_perm("attendance:admin")),
):
    check_rate_limit(owner_id, "attendance:query")
    facade = AttendanceFacade(db, owner_id, role=role)
    payload = await facade.delete_makeup(request_id=request_id)
    return ApiResponse(message=payload.get("summary") or "ok", data=payload.get("data") or {})


@router.post("/appeals", response_model=ApiResponse[AppealOut], summary="提交异常申诉")
async def create_appeal(
    body: AppealCreateIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    _perm: str = Depends(require_perm("attendance:self")),
):
    check_rate_limit(owner_id, "attendance:appeal")
    acquire_inflight(owner_id, "attendance:appeal")
    try:
        from app.services.attendance_makeup_service import AttendanceAppealService

        try:
            data = await AttendanceAppealService(db, owner_id).create(
                work_day=body.work_day, reason=body.reason, event_id=body.event_id
            )
        except ValueError as exc:
            code = str(exc)
            detail = {
                "invalid_date": "日期格式须为 YYYY-MM-DD",
                "date_out_of_range": "申诉日期超出允许范围",
                "reason_required": "请填写申诉说明",
                "event_not_found": "关联事件不存在或不属于当前用户",
            }.get(code, "申诉提交失败，请检查日期与说明")
            raise HTTPException(status_code=400, detail=detail) from None
        return ApiResponse(data=AppealOut(**data))
    finally:
        release_inflight(owner_id, "attendance:appeal")


@router.get("/appeals", response_model=ApiResponse[list[AppealOut]], summary="申诉列表")
async def list_appeals(
    scope: str = Query("self"),
    status: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    check_rate_limit(owner_id, "attendance:query")
    from app.services.attendance_makeup_service import AttendanceAppealService
    from app.services.attendance_scope import require_cross_owner_review, scope_is_cross_owner

    resolved = _resolved_scope(scope, role)
    if scope_is_cross_owner(resolved):
        require_cross_owner_review(role)
    items = await AttendanceAppealService(db, owner_id).list(scope=resolved, status=status)
    return ApiResponse(data=[AppealOut(**x) for x in items])


@router.post("/appeals/{appeal_id}/review", response_model=ApiResponse[AppealOut], summary="审核申诉")
async def review_appeal(
    appeal_id: str,
    body: AppealReviewIn,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
    _perm: str = Depends(require_perm("attendance:review")),
):
    check_rate_limit(owner_id, "attendance:query")
    from app.services.attendance_makeup_service import AttendanceAppealService

    try:
        data = await AttendanceAppealService(db, owner_id).review(
            appeal_id=appeal_id,
            reviewer_id=owner_id,
            approve=body.approve,
            comment=body.comment,
        )
    except ValueError as exc:
        code = str(exc)
        status = {
            "not_found": 404,
            "already_reviewed": 409,
            "self_review_denied": 403,
        }.get(code, 400)
        detail = {
            "not_found": "申诉不存在",
            "already_reviewed": "已审核",
            "self_review_denied": "不能审核自己的申诉",
        }.get(code, "审核失败")
        raise HTTPException(status_code=status, detail=detail) from exc
    return ApiResponse(data=AppealOut(**data))


@router.get("/report/monthly", response_model=ApiResponse[dict], summary="月度报表")
async def monthly_report(
    month: str | None = Query(None),
    scope: str = Query("self"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    check_rate_limit(owner_id, "attendance:query")
    facade = AttendanceFacade(db, owner_id, role=role)
    payload = await facade.get_report(month=month, scope=scope)
    data = payload.get("data") or {}
    if data.get("status") == "error":
        raise HTTPException(status_code=400, detail=payload.get("summary") or "报表参数无效")
    return ApiResponse(data=data)


@router.get("/report/export", summary="导出月度 CSV")
async def export_monthly(
    month: str | None = Query(None),
    scope: str = Query("self"),
    fmt: str = Query("csv", description="csv|xlsx"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    from fastapi.responses import Response

    from app.services.attendance_scope import (
        can_team_detail_with_dept,
        scope_is_cross_owner,
    )
    from app.services.org_department_service import OrgDepartmentService

    check_rate_limit(owner_id, "attendance:export")
    resolved = _resolved_scope(scope, role)
    owner_ids = None
    if scope_is_cross_owner(resolved):
        if not can_team_detail_with_dept(role):
            raise HTTPException(status_code=403, detail="当前角色缺少权限：attendance:team")
        ids, _, _ = await OrgDepartmentService(db).resolve_visible_owner_ids(
            viewer_owner_id=owner_id, role=role
        )
        owner_ids = ids
    report = AttendanceFacade(db, owner_id, role=role).report
    try:
        if (fmt or "").lower() == "xlsx":
            raw = await report.export_monthly_xlsx(month=month, scope=resolved, owner_ids=owner_ids)
            return Response(
                content=raw,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": "attachment; filename=attendance_monthly.xlsx"},
            )
        raw = await report.export_monthly_csv(month=month, scope=resolved, owner_ids=owner_ids)
        return Response(
            content=raw,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=attendance_monthly.csv"},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="月份参数无效，须为 YYYY-MM") from exc
    except RuntimeError as exc:
        if str(exc) == "pandas_required":
            raise HTTPException(status_code=503, detail="导出 Excel 需要 pandas，请改用 CSV") from exc
        raise
