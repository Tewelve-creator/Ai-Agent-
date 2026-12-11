"""AttendanceFacade：Tool / Agent / API 写读统一入口。

禁止绕过本层直接调用 Query 写路径或改 Daily。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import has_permission
from app.services.attendance_agent_service import AttendanceAgentService
from app.services.attendance_makeup_service import AttendanceAppealService, AttendanceMakeupService
from app.services.attendance_notify_service import AttendanceNotifyService
from app.services.attendance_query_service import AttendanceQueryService
from app.services.attendance_report_service import AttendanceReportService
from app.services.attendance_result import attendance_payload
from app.services.team_identity import can_see_raw_owner_id, redact_team_rows
from app.services.attendance_scope import (
    AttendanceScope,
    can_team_detail_with_dept,
    require_cross_owner_review,
    resolve_scope,
    scope_is_cross_owner,
)
from app.services.org_department_service import OrgDepartmentService, phone_tail

logger = logging.getLogger("app.attendance.facade")

# 强类别词（产品口径）；弱同义需搭配计数/考勤语境，避免「准时开会」误入
_CHECKIN_CATEGORY_STRONG_RE = re.compile(r"(标准进|晚进|早进)")
_CHECKIN_CATEGORY_WEAK_RE = re.compile(r"(准时|早到|正点|准点)")
_CHECKIN_COUNT_RE = re.compile(r"(多少|几人|人数|几个|有多少)")
_CHECKIN_CTX_RE = re.compile(r"(团队|部门|下属|全员|考勤|打卡|出勤)")


class AttendanceFacade:
    def __init__(self, db: AsyncSession, owner_id: str, role: str | None = None):
        self.db = db
        self.owner_id = owner_id
        self.role = role
        self.query = AttendanceQueryService(db, owner_id)
        self.agent_svc = AttendanceAgentService(db, owner_id)
        self.makeup = AttendanceMakeupService(db, owner_id)
        self.appeals = AttendanceAppealService(db, owner_id)
        self.report = AttendanceReportService(db, owner_id)
        self.notify = AttendanceNotifyService()

    def _scope(self, requested: str | None) -> AttendanceScope:
        return resolve_scope(self.role, requested)

    async def query_today(self) -> dict[str, Any]:
        data = await self.query.today()
        check_in = data.get("check_in") or "—"
        check_out = data.get("check_out") or "—"
        # 去掉 ISO 时区噪音，便于对话阅读
        if isinstance(check_in, str) and "T" in check_in:
            check_in = check_in.replace("T", " ").split("+")[0].split(".")[0]
        if isinstance(check_out, str) and "T" in check_out:
            check_out = check_out.replace("T", " ").split("+")[0].split(".")[0]
        status = data.get("status") or "—"
        status_cn = {
            "pending": "进行中",
            "complete": "完整",
            "absent": "缺勤/无记录",
        }.get(str(status), str(status))
        return attendance_payload(
            action="today",
            scope=AttendanceScope.SELF.value,
            data=data,
            summary=(
                f"今日 {data.get('work_day')}：{status_cn}，"
                f"上班 {check_in}，下班 {check_out}"
            ),
            insights=[
                *([f"迟到 {data.get('late_minutes')} 分钟"] if data.get("is_late") else []),
                *([f"早退 {data.get('early_leave_minutes')} 分钟"] if data.get("is_early_leave") else []),
            ],
        )

    async def query_summary(self, *, month: str | None = None) -> dict[str, Any]:
        data, insights, summary = await self.agent_svc.analyze_self(action="summary", month=month)
        return attendance_payload(
            action="summary",
            scope=AttendanceScope.SELF.value,
            data=data,
            summary=summary,
            insights=insights,
        )

    async def query_daily(
        self,
        *,
        day: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        scope: str | None = "self",
        limit: int = 100,
    ) -> dict[str, Any]:
        resolved = self._scope(scope)
        owner_ids = None
        if scope_is_cross_owner(resolved):
            owner_ids = await self._team_owner_filter()
        try:
            rows = await self.query.get_daily(
                day=day,
                date_from=date_from,
                date_to=date_to,
                scope=resolved,
                owner_ids=owner_ids,
                limit=limit,
            )
        except ValueError as exc:
            code = str(exc) or "invalid_date"
            return attendance_payload(
                action="daily",
                scope=resolved.value,
                data={"status": "error", "code": code},
                summary="日期参数无效" if "date" in code else "查询失败",
            )
        from app.services.team_identity import redact_team_rows

        rows = redact_team_rows(rows, role=self.role)
        return attendance_payload(
            action="daily",
            scope=resolved.value,
            data={"items": rows, "count": len(rows)},
            summary=f"共 {len(rows)} 条日汇总（scope={resolved.value}）",
        )

    async def query_stats(self, *, day: str | None = None, scope: str | None = "team") -> dict[str, Any]:
        resolved = self._scope(scope or "team")
        if not scope_is_cross_owner(resolved):
            data, insights, summary = await self.agent_svc.analyze_self(action="trend")
            return attendance_payload(
                action="stats",
                scope=resolved.value,
                data=data,
                summary=summary,
                insights=insights,
            )
        owner_ids = await self._team_owner_filter()
        stats = await self.query.team_day_stats(day=day, owner_ids=owner_ids)
        # 仅有 team、无 review 时只返回聚合计数，去掉名单与明细行
        can_detail = (
            has_permission(self.role, "attendance:review")
            or has_permission(self.role, "attendance:admin")
            or has_permission(self.role, "*")
        )
        if not can_detail:
            stats = {
                "work_day": stats.get("work_day"),
                "total": stats.get("total"),
                "late_count": stats.get("late_count"),
                "early_leave_count": stats.get("early_leave_count"),
                "absent_count": stats.get("absent_count"),
                "complete_count": stats.get("complete_count"),
            }
        else:
            from app.services.team_identity import redact_team_rows

            if stats.get("rows"):
                stats = {**stats, "rows": redact_team_rows(stats["rows"], role=self.role)}
        insights = [
            f"{stats['work_day']} 团队记录 {stats['total']} 人",
            f"迟到 {stats['late_count']}，缺勤 {stats['absent_count']}，完整 {stats['complete_count']}",
        ]
        return attendance_payload(
            action="stats",
            scope=resolved.value,
            data=stats,
            summary=insights[0] + "；" + insights[1],
            insights=insights,
        )

    async def query_events(self, *, scope: str | None = "self", limit: int = 50) -> dict[str, Any]:
        resolved = self._scope(scope)
        if scope_is_cross_owner(resolved):
            require_cross_owner_review(self.role)
        items = await self.query.events(scope=resolved, limit=limit)
        return attendance_payload(
            action="events",
            scope=resolved.value,
            data={"items": items, "count": len(items)},
            summary=f"最近 {len(items)} 条考勤事件",
        )

    async def analyze(self, *, action: str = "summary", month: str | None = None, days: int = 30) -> dict[str, Any]:
        data, insights, summary = await self.agent_svc.analyze_self(
            action=action, month=month, days=days
        )
        return attendance_payload(
            action=action or "analyze",
            scope=AttendanceScope.SELF.value,
            data=data,
            summary=summary,
            insights=insights,
        )

    async def create_makeup(
        self,
        *,
        work_day: str,
        punch_type: str = "in",
        reason: str = "",
        punch_time: str | None = None,
    ) -> dict[str, Any]:
        if not has_permission(self.role, "attendance:self") and not has_permission(self.role, "*"):
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail="当前角色缺少权限：attendance:self")
        try:
            data = await self.makeup.create(
                work_day=work_day,
                punch_type=punch_type,
                reason=reason,
                punch_time=punch_time,
            )
        except ValueError as exc:
            code = str(exc)
            msg = {
                "duplicate_pending": "该日该类型已有待审补卡，请勿重复提交",
                "duplicate_approved": "该日该类型补卡已通过，无需再次申请",
                "already_punched": "该日该类型已有打卡记录，无需再补卡",
                "invalid_date": "日期格式须为 YYYY-MM-DD",
                "date_out_of_range": "补卡日期超出允许范围（近 90 天内，不可未来）",
                "reason_required": "请填写补卡理由（至少 2 个字）",
            }.get(code, "补卡申请失败")
            return attendance_payload(
                action="makeup",
                scope=AttendanceScope.SELF.value,
                data={"status": "error", "code": code},
                summary=msg,
            )
        return attendance_payload(
            action="makeup",
            scope=AttendanceScope.SELF.value,
            data=data,
            summary=f"已提交 {work_day} {'下班' if punch_type == 'out' else '上班'}补卡，等待审核",
            insights=["补卡在考勤中心审批，不经过 OA"],
            links=[{"path": "/attendance", "label": "查看补卡记录"}],
        )

    async def list_makeup(self, *, scope: str | None = "self", status: str | None = None) -> dict[str, Any]:
        resolved = self._scope(scope)
        if scope_is_cross_owner(resolved):
            require_cross_owner_review(self.role)
        items = await self.makeup.list(scope=resolved, status=status)
        return attendance_payload(
            action="makeup_list",
            scope=resolved.value,
            data={"items": items, "count": len(items)},
            summary=f"补卡记录 {len(items)} 条",
        )

    def _is_admin_role(self) -> bool:
        from app.core.rbac import ROLE_ADMIN, normalize_role

        return normalize_role(self.role) == ROLE_ADMIN or has_permission(self.role, "*")

    async def review_makeup(
        self, *, request_id: str, approve: bool, comment: str = ""
    ) -> dict[str, Any]:
        if not has_permission(self.role, "attendance:review") and not has_permission(self.role, "*"):
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail="当前角色缺少权限：attendance:review")
        # 仅管理员可自审；HR/经理仍禁止审自己的单
        allow_self = self._is_admin_role()
        try:
            data = await self.makeup.review(
                request_id=request_id,
                reviewer_id=self.owner_id,
                approve=approve,
                comment=comment,
                allow_self_review=allow_self,
            )
        except ValueError as exc:
            code = str(exc)
            msg = {
                "not_found": "补卡单不存在",
                "already_reviewed": "该单已审核",
                "self_review_denied": "不能审核自己的补卡（仅管理员可自审）",
                "apply_conflict": "补卡落库冲突，请刷新后重试",
                "shift_unavailable": "班次未配置，无法落卡",
            }.get(code, "审核失败")
            return attendance_payload(
                action="makeup_review",
                scope=AttendanceScope.TEAM.value,
                data={"status": "error", "code": code},
                summary=msg,
            )
        try:
            await self.notify.notify_makeup_reviewed(
                owner_id=data["owner_id"],
                approved=approve,
                work_day=data["work_day"],
            )
        except Exception:  # noqa: BLE001 — 通知失败不影响审核结果
            logger.exception("notify_makeup_reviewed failed after approve")

        note = ""
        if approve and data.get("apply_note") == "already_punched":
            note = "（当日已有成功打卡，仅重算日汇总）"
        elif approve and data.get("applied") is False:
            note = "（未写入新流水）"
        return attendance_payload(
            action="makeup_review",
            scope=AttendanceScope.TEAM.value,
            data=data,
            summary=f"已{'通过' if approve else '驳回'} {data['work_day']} 补卡{note}",
        )

    async def delete_makeup(self, *, request_id: str) -> dict[str, Any]:
        """仅管理员可删除自己的补卡申请记录。"""
        from fastapi import HTTPException

        if not self._is_admin_role():
            raise HTTPException(status_code=403, detail="仅管理员可删除自己的补卡申请")
        try:
            data = await self.makeup.delete_own(request_id)
        except ValueError as exc:
            code = str(exc)
            if code == "not_found":
                raise HTTPException(status_code=404, detail="补卡单不存在或不属于当前用户") from None
            raise HTTPException(status_code=400, detail="删除失败") from None
        return attendance_payload(
            action="makeup_delete",
            scope=AttendanceScope.SELF.value,
            data=data,
            summary="已删除补卡申请",
        )

    async def _team_owner_filter(self, *, department_id: str | None = None) -> list[str]:
        """跨人明细过滤：始终限定为组织部门成员集合（含 HR 全员=已配置归属）。"""
        org = OrgDepartmentService(self.db)
        ids, _, _ = await org.resolve_visible_owner_ids(
            viewer_owner_id=self.owner_id,
            role=self.role,
            department_id=department_id,
        )
        return ids

    async def team_today(
        self, *, day: str | None = None, department_id: str | None = None
    ) -> dict[str, Any]:
        if not can_team_detail_with_dept(self.role):
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail="当前角色缺少权限：attendance:team")
        org = OrgDepartmentService(self.db)
        owner_ids, department, hint = await org.resolve_visible_owner_ids(
            viewer_owner_id=self.owner_id,
            role=self.role,
            department_id=department_id,
        )
        mem_map = await org.members_by_owner_ids(owner_ids)
        tails = {oid: phone_tail(m.phone) for oid, m in mem_map.items()}
        try:
            data = await self.query.team_today_roster(
                day=day,
                owner_ids=owner_ids,
                phone_tails=tails,
                department=department,
                hint=hint,
            )
        except ValueError as exc:
            code = str(exc) or "invalid_date"
            return attendance_payload(
                action="team_today",
                scope=AttendanceScope.TEAM.value,
                data={"status": "error", "code": code},
                summary={
                    "invalid_date": "日期参数无效，须为 YYYY-MM-DD",
                    "date_in_future": "不能查询未来日期",
                    "date_out_of_range": "仅支持近 90 天内的日期",
                }.get(code, "日期参数无效"),
            )
        from app.services.team_identity import redact_team_rows

        scope_key = (department or {}).get("id") or "org"
        data = {
            **data,
            "items": redact_team_rows(data.get("items") or [], role=self.role, scope_key=scope_key),
        }
        return attendance_payload(
            action="team_today",
            scope=AttendanceScope.TEAM.value,
            data=data,
            summary=(
                f"{data.get('work_day')} 团队 {data.get('total')} 人："
                f"完整 {data.get('complete_count')}，缺勤 {data.get('absent_count')}"
            ),
            insights=[hint] if hint else [],
        )

    async def get_report(self, *, month: str | None = None, scope: str | None = "self") -> dict[str, Any]:
        resolved = self._scope(scope)
        owner_ids: list[str] | None = None
        if scope_is_cross_owner(resolved):
            if not can_team_detail_with_dept(self.role):
                from fastapi import HTTPException

                raise HTTPException(status_code=403, detail="当前角色缺少权限：attendance:team")
            # TEAM/ORG 明细一律按部门成员图过滤（与 team/today 口径一致）
            owner_ids = await self._team_owner_filter()
        try:
            data = await self.report.monthly_report(
                month=month, scope=resolved, owner_ids=owner_ids
            )
        except ValueError as exc:
            code = str(exc) or "invalid_month"
            return attendance_payload(
                action="report",
                scope=resolved.value,
                data={"status": "error", "code": code},
                summary="月份参数无效，须为 YYYY-MM",
            )
        if scope_is_cross_owner(resolved) and data.get("rows"):
            from app.services.team_identity import redact_team_rows

            data = {**data, "rows": redact_team_rows(data["rows"], role=self.role)}
        return attendance_payload(
            action="report",
            scope=resolved.value,
            data=data,
            summary=(
                f"{data['year_month']} 报表：完整 {data['complete_days']}，"
                f"迟到 {data['late_days']}，缺勤 {data['absent_days']}"
            ),
        )

    def _can_team(self) -> bool:
        return bool(
            has_permission(self.role, "attendance:team")
            or has_permission(self.role, "attendance:review")
            or has_permission(self.role, "attendance:admin")
            or has_permission(self.role, "*")
        )

    def _deny_team_scope(self, *, question: str = "") -> dict[str, Any]:
        return attendance_payload(
            action="denied",
            scope=AttendanceScope.SELF.value,
            data={"status": "forbidden", "requested": "team"},
            summary="当前角色仅可查看本人出勤，无法查询团队或全员数据。可问「我今日出勤」「本月考勤」。",
            insights=["权限由登录角色强制校验，不走 OA 审批"],
            links=[{"path": "/attendance", "label": "打开考勤中心（我的）"}],
        )

    def _person_label(self, item: dict[str, Any]) -> str:
        """对外展示标签：优先脱敏尾号 / display_id，避免泄露可逆 owner_id。"""
        if not isinstance(item, dict):
            return "未知成员"
        tail = str(item.get("phone_tail") or "").strip()
        if tail:
            return tail if tail.startswith("*") else f"****{tail[-4:]}"
        display = str(item.get("display_id") or "").strip()
        if display:
            return f"成员{display[:8]}"
        oid = str(item.get("owner_id") or "").strip()
        if oid and can_see_raw_owner_id(self.role):
            return f"{oid[:8]}…" if len(oid) > 8 else oid
        return "未知成员"

    @staticmethod
    def _safe_query_error_summary(exc: BaseException) -> str:
        """对外错误文案：不回传内部异常细节（库表/堆栈/路径）。"""
        try:
            from fastapi import HTTPException

            if isinstance(exc, HTTPException):
                detail = exc.detail
                if isinstance(detail, str) and detail.strip():
                    return detail.strip()[:120]
                return "当前无权查看团队出勤，或请求无效。"
        except Exception:  # noqa: BLE001
            pass
        return "团队出勤查询失败，请稍后重试。"

    async def _team_today_for_agent(self, *, day: str | None = None) -> dict[str, Any]:
        """团队今日查询：HTTP 权限错误原样抛出；其它异常转为安全 payload。"""
        from fastapi import HTTPException

        try:
            return await self.team_today(day=day)
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("[attendance] team_today failed")
            return attendance_payload(
                action="team_today",
                scope=AttendanceScope.TEAM.value,
                data={"status": "error", "code": "team_today_failed"},
                summary=self._safe_query_error_summary(exc),
                skip_auto_docx=True,
            )

    @staticmethod
    def _wants_checkin_category_stats(question: str) -> bool:
        """是否询问上班类别人数（标准进/晚进/早进等），而非默认花名册。"""
        q = (question or "").strip()
        if not q:
            return False
        strong = _CHECKIN_CATEGORY_STRONG_RE.findall(q)
        weak = _CHECKIN_CATEGORY_WEAK_RE.search(q)
        count = _CHECKIN_COUNT_RE.search(q)
        ctx = _CHECKIN_CTX_RE.search(q)
        # 强词 + 计数 / 多类别并列
        if strong and (count or len(strong) >= 2 or weak):
            return True
        # 弱词必须同时有计数，且带团队/考勤语境（或已有强词，上面已覆盖）
        if weak and count and ctx:
            return True
        return False

    @staticmethod
    def _is_late_check_in(item: dict[str, Any]) -> bool:
        if not isinstance(item, dict):
            return False
        if item.get("is_late"):
            return True
        return str(item.get("check_in_status") or "").strip().lower() == "late"

    @staticmethod
    def _is_makeup_check_in(item: dict[str, Any]) -> bool:
        if not isinstance(item, dict):
            return False
        status = str(item.get("check_in_status") or "").strip().lower()
        source = str(item.get("check_in_source") or "").strip().lower()
        return status == "makeup" or source == "makeup"

    @classmethod
    def _is_standard_check_in(cls, item: dict[str, Any]) -> bool:
        """现场/正常上班且未迟到 → 标准进；补卡不算标准进。"""
        if not isinstance(item, dict):
            return False
        if not item.get("check_in"):
            return False
        if cls._is_late_check_in(item):
            return False
        if cls._is_makeup_check_in(item):
            return False
        return True

    @staticmethod
    def _wants_self_scope(question: str) -> bool:
        """明确本人语义才锁定 self；「我的团队/部门」等不锁本人。"""
        q = (question or "").strip()
        if not q:
            return False
        # 先去掉「我的团队」类短语，避免「我的」误伤团队问法
        q_self = re.sub(
            r"我的\s*(团队|部门|下属|组员|组|科室|全员|同事)",
            "",
            q,
        )
        return bool(re.search(r"(本人|自己|我的|我今日|我今天|我本月|查我|看我)", q_self))

    def _format_checkin_category_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """按上班类别回答：标准进 / 晚进人数 + 早进能力说明（当前未单独记早进）。"""
        if not isinstance(payload, dict):
            return attendance_payload(
                action="checkin_category",
                scope=AttendanceScope.TEAM.value,
                data={"status": "error", "code": "invalid_payload"},
                summary="考勤数据异常，请稍后重试。",
                skip_auto_docx=True,
            )
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        # team_today 日期错误等：原样返回，勿伪装成「0 人统计」
        if data.get("status") == "error":
            err = dict(payload)
            err["skip_auto_docx"] = True
            return err

        raw_items = data.get("items") or []
        if not isinstance(raw_items, list):
            raw_items = []
        items = [i for i in raw_items if isinstance(i, dict)]
        work_day = data.get("work_day") or ""
        dept = data.get("department")
        dept_name = (dept.get("name") if isinstance(dept, dict) else None) or "本部门"

        standard = [i for i in items if self._is_standard_check_in(i)]
        late = [i for i in items if self._is_late_check_in(i)]
        makeup = [i for i in items if self._is_makeup_check_in(i)]
        punched = [i for i in items if i.get("check_in")]
        not_in = [i for i in items if not i.get("check_in")]

        def names(rows: list[dict[str, Any]], limit: int = 12) -> str:
            if not rows:
                return "无"
            labels = [self._person_label(r) for r in rows[:limit]]
            extra = f" 等{len(rows)}人" if len(rows) > limit else ""
            return "、".join(labels) + extra

        lines = [
            f"「{work_day} {dept_name}上班类别统计（共 {len(items)} 人）」",
            f"标准进 {len(standard)} 人：{names(standard)}",
            f"晚进（迟到） {len(late)} 人：{names(late)}",
            f"补卡上班 {len(makeup)} 人：{names(makeup)}",
            "早进：当前规则未单独记早进；上班早于标准点仍记为准时/标准进。",
            f"（参考）已打卡 {len(punched)} 人，尚未上班打卡 {len(not_in)} 人",
        ]
        insights = [
            f"标准进 {len(standard)}，晚进 {len(late)}，补卡 {len(makeup)}，早进未单独统计",
            "早进需产品开通「早于上班点」标记后才可计数",
        ]
        cat_data = {
            # 仅返回统计所需字段，禁止把花名册 items（含打卡时刻/身份）塞进 Agent SSE output
            "work_day": work_day,
            "department": {"name": dept_name},
            "total": len(items),
            "standard_in_count": len(standard),
            "late_in_count": len(late),
            "makeup_in_count": len(makeup),
            "early_in_count": None,
            "early_in_supported": False,
            "standard_in": [self._person_label(i) for i in standard],
            "late_in": [self._person_label(i) for i in late],
            "makeup_in": [self._person_label(i) for i in makeup],
            "punched_count": len(punched),
            "not_checked_in_count": len(not_in),
        }
        return attendance_payload(
            action="checkin_category",
            scope=str(payload.get("scope") or AttendanceScope.TEAM.value),
            data=cat_data,
            summary="\n".join(lines),
            insights=insights,
            links=[{"path": "/attendance?tab=team-today", "label": "打开考勤中心 · 团队今日"}],
            skip_auto_docx=True,
        )

    def _format_team_today_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """把团队今日花名册整理成摘要；Agent SSE 不回传原始 items（含时刻/身份）。"""
        if not isinstance(payload, dict):
            return attendance_payload(
                action="team_today",
                scope=AttendanceScope.TEAM.value,
                data={"status": "error", "code": "invalid_payload"},
                summary="考勤数据异常，请稍后重试。",
                skip_auto_docx=True,
            )
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        if data.get("status") == "error":
            err = dict(payload)
            err["skip_auto_docx"] = True
            return err

        raw_items = data.get("items") or []
        if not isinstance(raw_items, list):
            raw_items = []
        items = [i for i in raw_items if isinstance(i, dict)]
        work_day = data.get("work_day") or ""
        dept = data.get("department") or {}
        dept_name = (dept.get("name") if isinstance(dept, dict) else None) or "本部门"

        punched = [i for i in items if i.get("check_in") or i.get("status") in {"pending", "complete"}]
        not_punched = [i for i in items if not i.get("check_in") and i.get("status") == "absent"]
        late = [i for i in items if self._is_late_check_in(i)]
        early = [i for i in items if i.get("is_early_leave")]
        complete = [i for i in items if i.get("status") == "complete"]
        pending = [i for i in items if i.get("status") == "pending"]

        def names(rows: list[dict[str, Any]], limit: int = 20) -> str:
            if not rows:
                return "无"
            labels = [self._person_label(r) for r in rows[:limit]]
            extra = f" 等{len(rows)}人" if len(rows) > limit else ""
            return "、".join(labels) + extra

        lines = [
            f"「{work_day} {dept_name}团队今日出勤（共 {len(items)} 人）」",
            f"已打卡 {len(punched)} 人：{names(punched)}",
            f"未打卡/缺勤 {len(not_punched)} 人：{names(not_punched)}",
            f"迟到 {len(late)} 人：{names(late)}",
            f"早退 {len(early)} 人：{names(early)}",
            f"完整 {len(complete)} 人，进行中 {len(pending)} 人",
        ]
        insights = [
            f"完整 {data.get('complete_count', len(complete))}，进行中 {data.get('pending_count', len(pending))}",
            f"迟到 {data.get('late_count', len(late))}，缺勤 {data.get('absent_count', len(not_punched))}",
        ]
        if data.get("hint"):
            insights.append(str(data.get("hint")))
        safe_data = {
            "work_day": work_day,
            "department": {"name": dept_name},
            "total": len(items),
            "punched_count": len(punched),
            "not_punched_count": len(not_punched),
            "late_count": len(late),
            "early_leave_count": len(early),
            "complete_count": data.get("complete_count", len(complete)),
            "pending_count": data.get("pending_count", len(pending)),
            "punched": [self._person_label(i) for i in punched],
            "not_punched": [self._person_label(i) for i in not_punched],
            "late": [self._person_label(i) for i in late],
        }
        return attendance_payload(
            action=str(payload.get("action") or "team_today"),
            scope=str(payload.get("scope") or AttendanceScope.TEAM.value),
            data=safe_data,
            summary="\n".join(lines),
            insights=insights,
            links=[{"path": "/attendance?tab=team-today", "label": "打开考勤中心 · 团队今日"}],
            skip_auto_docx=True,
        )

    async def handle_agent_action(
        self,
        *,
        action: str | None = None,
        month: str | None = None,
        day: str | None = None,
        scope: str | None = None,
        question: str | None = None,
        punch_type: str | None = None,
        reason: str | None = None,
        confirm: bool | None = None,
    ) -> dict[str, Any]:
        """出勤洞察约束（必须执行，不依赖提示词）：
        - 员工：仅本人今日 / 本月概况
        - 部门经理：团队今日 + 本月团队
        - HR / 管理员：可见范围内全员（含团队统计与报表），不走 OA
        """
        act = (action or "").strip().lower()
        # 忽略无意义的「insight」强制动作，完全按用户提问路由
        if act in {"insight", "overview", "default"}:
            act = ""
        q = (question or "").strip()
        # 避免「查看」等词误伤；「我的团队」不锁 self
        wants_self = self._wants_self_scope(q)
        wants_team = (
            ("团队" in q)
            or ("部门" in q)
            or ("下属" in q)
            or ("全员" in q)
            or ("所有人" in q)
            or ("所有员工" in q)
            or act in {"stats", "team", "org", "all", "team_today"}
        )
        wants_month = ("本月" in q) or ("这个月" in q) or ("月度" in q) or act in {"report", "summary"}
        wants_today = (
            ("今天" in q)
            or ("今日" in q)
            or act in {"today", "today_status", "team_today"}
        )
        wants_category = self._wants_checkin_category_stats(q)
        # 类别人数问法未写「今天」时，默认按今日团队统计（非月报）
        if wants_category and not wants_month:
            wants_today = True
            if not wants_self:
                wants_team = True

        # action=today 但问句含团队 → 按团队处理
        if act in {"today", "today_status"} and wants_team:
            act = "team_today"
            wants_today = True

        wants_makeup = act in {
            "makeup",
            "makeup_guide",
            "makeup_confirm",
            "makeup_create",
            "appeal",
        } or ("补卡" in q and ("申请" in q or "忘记" in q))
        if wants_makeup:
            from datetime import datetime, timedelta, timezone

            from app.services.attendance_rules import punch_day_for

            org = await self.query.settings()
            work_day = day or punch_day_for(
                datetime.now(timezone.utc), org.get("timezone") or "Asia/Shanghai"
            )
            if "昨天" in q and not day:
                d = datetime.strptime(work_day, "%Y-%m-%d").date() - timedelta(days=1)
                work_day = d.isoformat()
            confirmed = bool(confirm) and act == "makeup_confirm"
            if act == "makeup_create":
                confirmed = False
            if not confirmed:
                punch_label = "下班" if (punch_type or "in") == "out" else "上班"
                return attendance_payload(
                    action="makeup_guide",
                    scope=AttendanceScope.SELF.value,
                    data={
                        "suggested_work_day": work_day,
                        "suggested_punch_type": punch_type or "in",
                        "status": "guide",
                    },
                    summary=(
                        f"检测到补卡意向：建议为 {work_day} 提交{punch_label}补卡。"
                        "请打开考勤中心填写理由后提交（考勤内审批，不走 OA）。"
                    ),
                    insights=["补卡需人工审核；助手默认只引导，不自动建单"],
                    links=[{"path": "/attendance", "label": "去考勤中心补卡"}],
                )
            return await self.create_makeup(
                work_day=work_day,
                punch_type=punch_type or "in",
                reason=reason or q or "忘记打卡",
            )

        if act in {"events", "fail", "failure"} or ("失败" in q or ("为什么" in q and "打卡" in q)):
            return await self.query_events(scope="self")

        # 团队 / 全员：无 team 权限直接拒绝（员工不可越权）
        if wants_team and not wants_self:
            if not self._can_team():
                return self._deny_team_scope(question=q)
            if wants_month and not wants_today and not wants_category:
                return await self.get_report(month=month, scope=scope or "team")
            # 上班类别统计（标准进/晚进/早进说明）优先于默认花名册
            if wants_category:
                roster = await self._team_today_for_agent(day=day)
                return self._format_checkin_category_payload(roster)
            # 团队今日：走花名册，列出已打卡/未打卡/迟到人员
            if wants_today or act in {"team_today", "stats", "team"} or not wants_month:
                if wants_month and wants_today:
                    today_pack = self._format_team_today_payload(await self.team_today(day=day))
                    month_rep = await self.get_report(month=month, scope=scope or "team")
                    return attendance_payload(
                        action="team_insight",
                        scope="TEAM",
                        data={"today": today_pack.get("data"), "month": month_rep.get("data")},
                        summary=(
                            f"{today_pack.get('summary') or ''}\n\n{month_rep.get('summary') or ''}"
                        ).strip(),
                        insights=list(today_pack.get("insights") or [])[:3]
                        + list(month_rep.get("insights") or [])[:2],
                        links=[{"path": "/attendance", "label": "打开考勤中心"}],
                        skip_auto_docx=True,
                    )
                return self._format_team_today_payload(await self.team_today(day=day))

        # 本人：今日 / 本月
        if wants_today and not wants_team:
            return await self.query_today()
        if wants_month and not wants_team:
            return await self.query_summary(month=month)
        if act in {"trend", "analyze", "recent"}:
            return await self.analyze(action="trend", days=30)
        if act in {"daily"}:
            return await self.query_daily(day=day, scope="self")
        if act in {"report"}:
            sc = "team" if self._can_team() and not wants_self else "self"
            if sc == "team" and not self._can_team():
                return self._deny_team_scope(question=q)
            return await self.get_report(month=month, scope=scope or sc)

        # 未点名范围：有 team 权限默认给团队今日；类别问法走类别统计
        if self._can_team() and not wants_self:
            roster = await self._team_today_for_agent(day=day)
            if wants_category:
                return self._format_checkin_category_payload(roster)
            return self._format_team_today_payload(roster)
        today = await self.query_today()
        summary = await self.query_summary(month=month)
        return attendance_payload(
            action="self_insight",
            scope=AttendanceScope.SELF.value,
            data={"today": today.get("data"), "summary": summary.get("data")},
            summary=f"{today.get('summary') or ''}\n{summary.get('summary') or ''}".strip(),
            insights=list(today.get("insights") or [])[:2] + list(summary.get("insights") or [])[:3],
            links=[{"path": "/attendance", "label": "打开考勤中心"}],
        )
