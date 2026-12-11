"""组织部门与成员归属服务。"""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import owner_id_for_phone
from app.core.rbac import has_permission
from app.models.org import OrgDepartment, OrgDepartmentMember
from app.services.org_audit import append_org_audit

_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
_CODE_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")
_MAX_MEMBERS = 500


def _norm_phone(phone: str) -> str:
    digits = (phone or "").strip()
    if not _PHONE_RE.match(digits):
        raise ValueError("invalid_phone")
    return digits


def phone_tail(phone: str) -> str:
    digits = (phone or "").strip()
    return digits[-4:] if len(digits) >= 4 else digits


def _dept_dict(d: OrgDepartment) -> dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name,
        "code": d.code,
        "enabled": bool(d.enabled),
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


def _member_dict(m: OrgDepartmentMember, *, full_phone: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": m.id,
        "department_id": m.department_id,
        "owner_id": m.owner_id,
        "is_manager": bool(m.is_manager),
        "phone_tail": phone_tail(m.phone),
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }
    if full_phone:
        out["phone"] = m.phone
    return out


class OrgDepartmentService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_departments(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        stmt = select(OrgDepartment).order_by(OrgDepartment.created_at.asc())
        if enabled_only:
            stmt = stmt.where(OrgDepartment.enabled.is_(True))
        rows = (await self.db.execute(stmt)).scalars().all()
        return [_dept_dict(r) for r in rows]

    async def get_department(self, department_id: str) -> OrgDepartment | None:
        return await self.db.get(OrgDepartment, department_id)

    async def create_department(self, *, name: str, code: str, enabled: bool = True) -> dict[str, Any]:
        name = (name or "").strip()
        code = (code or "").strip()
        if not name or len(name) > 128:
            raise ValueError("invalid_name")
        if not _CODE_RE.match(code):
            raise ValueError("invalid_code")
        existing = (
            await self.db.execute(select(OrgDepartment).where(OrgDepartment.code == code))
        ).scalar_one_or_none()
        if existing:
            raise ValueError("duplicate_code")
        row = OrgDepartment(name=name, code=code, enabled=bool(enabled))
        self.db.add(row)
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ValueError("duplicate_code") from exc
        await self.db.refresh(row)
        return _dept_dict(row)

    async def update_department(
        self,
        department_id: str,
        *,
        name: str | None = None,
        code: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        row = await self.get_department(department_id)
        if not row:
            raise ValueError("not_found")
        if name is not None:
            name = name.strip()
            if not name or len(name) > 128:
                raise ValueError("invalid_name")
            row.name = name
        if code is not None:
            code = code.strip()
            if not _CODE_RE.match(code):
                raise ValueError("invalid_code")
            clash = (
                await self.db.execute(
                    select(OrgDepartment).where(OrgDepartment.code == code, OrgDepartment.id != department_id)
                )
            ).scalar_one_or_none()
            if clash:
                raise ValueError("duplicate_code")
            row.code = code
        if enabled is not None:
            row.enabled = bool(enabled)
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ValueError("duplicate_code") from exc
        await self.db.refresh(row)
        return _dept_dict(row)

    async def list_members(self, department_id: str, *, full_phone: bool = True) -> list[dict[str, Any]]:
        rows = (
            await self.db.execute(
                select(OrgDepartmentMember)
                .where(OrgDepartmentMember.department_id == department_id)
                .order_by(OrgDepartmentMember.created_at.asc())
            )
        ).scalars().all()
        return [_member_dict(m, full_phone=full_phone) for m in rows]

    async def replace_members(
        self,
        department_id: str,
        members: list[dict[str, Any]],
        *,
        confirm_empty: bool = False,
        actor_owner_id: str = "",
    ) -> dict[str, Any]:
        """全量替换部门成员。body 项：{phone, is_manager?}。

        返回 {"members", "role_sync_warnings", "role_sync_applied"}。
        """
        dept = await self.get_department(department_id)
        if not dept:
            raise ValueError("not_found")

        if len(members or []) > _MAX_MEMBERS:
            raise ValueError("members_too_many")

        if not (members or []) and not confirm_empty:
            raise ValueError("confirm_empty_required")

        before = await self.list_members(department_id, full_phone=True)

        normalized: list[tuple[str, bool]] = []
        seen: set[str] = set()
        for raw in members or []:
            phone = _norm_phone(str(raw.get("phone") or ""))
            if phone in seen:
                raise ValueError("duplicate_phone_in_payload")
            seen.add(phone)
            normalized.append((phone, bool(raw.get("is_manager"))))

        # 全局一人一部门：若手机号已在其他部门，先删旧归属
        for phone, _ in normalized:
            existing = (
                await self.db.execute(select(OrgDepartmentMember).where(OrgDepartmentMember.phone == phone))
            ).scalar_one_or_none()
            if existing and existing.department_id != department_id:
                await self.db.delete(existing)

        old = (
            await self.db.execute(
                select(OrgDepartmentMember).where(OrgDepartmentMember.department_id == department_id)
            )
        ).scalars().all()
        for row in old:
            await self.db.delete(row)
        await self.db.flush()

        for phone, is_manager in normalized:
            self.db.add(
                OrgDepartmentMember(
                    department_id=department_id,
                    phone=phone,
                    owner_id=owner_id_for_phone(phone),
                    is_manager=is_manager,
                )
            )
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ValueError("phone_conflict") from exc
        after = await self.list_members(department_id, full_phone=True)
        sync = self._sync_manager_roles(
            before=before,
            after_members=normalized,
            actor_owner_id=actor_owner_id or "",
        )
        try:
            append_org_audit(
                {
                    "action": "replace_members",
                    "department_id": department_id,
                    "department_code": dept.code,
                    "actor_owner_id": actor_owner_id or "",
                    "before_count": len(before),
                    "after_count": len(after),
                    "before": [
                        {"phone": m.get("phone"), "is_manager": m.get("is_manager")} for m in before
                    ],
                    "after": [
                        {"phone": m.get("phone"), "is_manager": m.get("is_manager")} for m in after
                    ],
                    "role_sync": {
                        "applied": sync.get("applied_count", 0),
                        "warnings": sync.get("warnings", []),
                    },
                }
            )
        except Exception:  # noqa: BLE001
            pass
        return {
            "members": after,
            "role_sync_warnings": sync.get("warnings") or [],
            "role_sync_applied": int(sync.get("applied_count") or 0),
        }

    @staticmethod
    def _sync_manager_roles(
        *,
        before: list[dict[str, Any]],
        after_members: list[tuple[str, bool]],
        actor_owner_id: str,
    ) -> dict[str, Any]:
        """部门勾选「部门经理」时联动角色锁定。

        - 勾选：原子条件写入 dept_manager（不覆盖 HR/财务/管理员）
        - 取消勾选/移出：仅解锁 source=org_manager 的部门经理锁定
        - 异常写入 warnings，不抛到外层（成员已落库）
        """
        import logging

        from app.services import rbac_assignment

        log = logging.getLogger("app.services.org_department")
        after_map = {phone: is_mgr for phone, is_mgr in after_members}
        before_map = {
            str(m.get("phone") or ""): bool(m.get("is_manager"))
            for m in before
            if m.get("phone")
        }
        warnings: list[dict[str, str]] = []
        applied = 0

        def _warn(phone: str, code: str, message: str) -> None:
            warnings.append({"phone": phone, "code": code, "message": message})

        def _lock(phone: str) -> None:
            nonlocal applied
            try:
                result = rbac_assignment.apply_org_manager_lock(
                    phone, assigned_by=actor_owner_id
                )
            except ValueError as exc:
                log.warning("org manager lock failed phone=%s err=%s", phone, exc)
                _warn(phone, "invalid_phone", str(exc))
                return
            except OSError as exc:
                log.exception("org manager lock IO error phone=%s", phone)
                _warn(phone, "io_error", f"角色锁定写入失败：{exc}")
                return
            except Exception as exc:  # noqa: BLE001
                log.exception("org manager lock unexpected phone=%s", phone)
                _warn(phone, "sync_error", f"角色锁定异常：{exc}")
                return
            if result.get("applied"):
                applied += 1
            elif result.get("skipped") and result.get("skip_code") == "higher_role":
                _warn(
                    phone,
                    "higher_role",
                    str(result.get("message") or "已有更高角色，未覆盖"),
                )

        def _unlock(phone: str) -> None:
            nonlocal applied
            try:
                result = rbac_assignment.release_org_manager_lock(
                    phone, assigned_by=actor_owner_id
                )
            except ValueError as exc:
                log.warning("org manager unlock failed phone=%s err=%s", phone, exc)
                _warn(phone, "invalid_phone", str(exc))
                return
            except OSError as exc:
                log.exception("org manager unlock IO error phone=%s", phone)
                _warn(phone, "io_error", f"角色解锁写入失败：{exc}")
                return
            except Exception as exc:  # noqa: BLE001
                log.exception("org manager unlock unexpected phone=%s", phone)
                _warn(phone, "sync_error", f"角色解锁异常：{exc}")
                return
            if result.get("applied"):
                applied += 1
            elif result.get("skipped") and result.get("skip_code") == "manual_lock":
                _warn(
                    phone,
                    "manual_lock",
                    str(result.get("message") or "手动部门经理锁定未自动解锁"),
                )

        for phone, is_manager in after_members:
            if is_manager:
                _lock(phone)
            else:
                _unlock(phone)

        for phone, was_manager in before_map.items():
            if phone in after_map:
                continue
            if was_manager:
                _unlock(phone)

        return {"warnings": warnings, "applied_count": applied}

    async def membership_by_owner(self, owner_id: str) -> OrgDepartmentMember | None:
        return (
            await self.db.execute(
                select(OrgDepartmentMember).where(OrgDepartmentMember.owner_id == owner_id).limit(1)
            )
        ).scalar_one_or_none()

    async def membership_by_phone(self, phone: str) -> OrgDepartmentMember | None:
        try:
            digits = _norm_phone(phone)
        except ValueError:
            return None
        return (
            await self.db.execute(
                select(OrgDepartmentMember).where(OrgDepartmentMember.phone == digits).limit(1)
            )
        ).scalar_one_or_none()

    async def member_owner_ids(self, department_id: str) -> list[str]:
        rows = (
            await self.db.execute(
                select(OrgDepartmentMember.owner_id).where(
                    OrgDepartmentMember.department_id == department_id
                )
            )
        ).all()
        return [r[0] for r in rows]

    async def all_member_owner_ids(self, *, enabled_depts_only: bool = True) -> list[str]:
        stmt = select(OrgDepartmentMember.owner_id)
        if enabled_depts_only:
            stmt = stmt.join(
                OrgDepartment, OrgDepartment.id == OrgDepartmentMember.department_id
            ).where(OrgDepartment.enabled.is_(True))
        rows = (await self.db.execute(stmt)).all()
        return list({r[0] for r in rows})

    async def members_by_owner_ids(self, owner_ids: list[str]) -> dict[str, OrgDepartmentMember]:
        if not owner_ids:
            return {}
        rows = (
            await self.db.execute(
                select(OrgDepartmentMember).where(OrgDepartmentMember.owner_id.in_(owner_ids))
            )
        ).scalars().all()
        return {m.owner_id: m for m in rows}

    async def me_department(self, owner_id: str, *, role: str | None = None) -> dict[str, Any]:
        mem = await self.membership_by_owner(owner_id)
        if not mem:
            return {"department": None, "membership": None, "members": [], "hint": "未配置部门归属，请联系管理员"}
        dept = await self.get_department(mem.department_id)
        if dept and not dept.enabled:
            return {
                "department": _dept_dict(dept),
                "membership": _member_dict(mem, full_phone=False),
                "members": [],
                "hint": "所属部门已停用",
            }
        can_list = (
            has_permission(role, "attendance:review")
            or has_permission(role, "attendance:admin")
            or has_permission(role, "*")
            or (has_permission(role, "attendance:team") and bool(mem.is_manager))
        )
        members = (
            await self.list_members(mem.department_id, full_phone=False) if can_list else []
        )
        return {
            "department": _dept_dict(dept) if dept else None,
            "membership": _member_dict(mem, full_phone=False),
            "members": members,
            "hint": None if can_list else "成员名单仅部门经理/HR 可见",
        }

    async def resolve_visible_owner_ids(
        self,
        *,
        viewer_owner_id: str,
        role: str | None,
        department_id: str | None = None,
    ) -> tuple[list[str], dict[str, Any] | None, str | None]:
        """返回 (owner_ids, department_dict|None, hint)。

        - review/admin：可传 department_id；未传则全员（已配置且部门启用）。
        - 仅 team：须本部门 enabled + membership.is_manager；否则空列表 + hint。
        """
        can_all = (
            has_permission(role, "attendance:review")
            or has_permission(role, "attendance:admin")
            or has_permission(role, "*")
        )
        if can_all:
            if department_id:
                dept = await self.get_department(department_id)
                if not dept:
                    raise HTTPException(status_code=404, detail="部门不存在")
                if not dept.enabled:
                    return [], _dept_dict(dept), "该部门已停用"
                ids = await self.member_owner_ids(department_id)
                return ids, _dept_dict(dept), None if ids else "该部门暂无成员"
            ids = await self.all_member_owner_ids(enabled_depts_only=True)
            return ids, None, None if ids else "尚未配置任何部门成员"
        # dept_manager 等仅有 team
        if department_id:
            raise HTTPException(status_code=403, detail="无权查看其他部门")
        mem = await self.membership_by_owner(viewer_owner_id)
        if not mem:
            return [], None, "未配置部门归属，请联系管理员在设置中配置部门成员"
        if not mem.is_manager:
            return [], None, "需勾选「部门经理」后方可查看团队打卡名单"
        dept = await self.get_department(mem.department_id)
        if not dept:
            return [], None, "所属部门不存在"
        if not dept.enabled:
            return [], _dept_dict(dept), "所属部门已停用"
        ids = await self.member_owner_ids(mem.department_id)
        return ids, _dept_dict(dept), None if ids else "本部门暂无成员"
