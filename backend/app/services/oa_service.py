"""OA 办公管理 Service（体验模式按角色过滤待办 / 校验审批）。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import (
    has_permission,
    nodes_for_flow_type,
    normalize_role,
    role_can_approve_flow,
)
from app.models.oa import OAFlow
from app.schemas.oa import OAAction, OAFlowCreate, OAFlowOut, OAListData
from app.services import notification_service
from app.services.oa_seed import SEED_FLOWS, SEED_META


def _norm_account(email: str | None) -> str:
    return (email or "").strip().lower()


class OAService:
    def __init__(self, db: AsyncSession, owner_id: str = "", role: str | None = None):
        self.db = db
        self.owner_id = (owner_id or "").strip()
        self.role = normalize_role(role)

    def _owner_clause(self):
        """OA 是全公司共享流程池：所有登录身份看到同一批单据，
        再按「待我审批 / 我发起的 / 已处理 / 抄送我的」关系分类隔离视图。"""
        return OAFlow.id >= 0

    async def ensure_seed(self) -> None:
        """空账号注入演示单据，便于不同角色立刻看到可批/可看差异。"""
        # 库内已有任意 OA 单据则跳过（避免 flow_no 唯一冲突导致启动 degraded）
        any_total = await self.db.scalar(select(func.count()).select_from(OAFlow))
        if any_total and int(any_total) > 0:
            return

        total = await self.db.scalar(
            select(func.count()).select_from(OAFlow).where(self._owner_clause())
        )
        if total and int(total) > 0:
            return

        # flow_no 全局唯一：其它 owner 已有同号种子时跳过，避免启动 IntegrityError
        existing_nos = set((await self.db.scalars(select(OAFlow.flow_no))).all())

        now = datetime.now(timezone.utc)
        added = 0
        for payload in SEED_FLOWS:
            meta = SEED_META.get(payload.title, {})
            is_draft = payload.status == "draft"
            nodes = nodes_for_flow_type(payload.flow_type, draft=is_draft)
            # 报销演示单直接落到财务节点，方便财务角色一登录就有待办
            if payload.flow_type == "reimburse" and payload.status == "pending":
                for n in nodes:
                    if n["name"] == "部门经理审批":
                        n["status"] = "done"
                    elif n["name"] == "财务审批":
                        n["status"] = "current"
                    elif n["name"] == "申请人发起":
                        n["status"] = "done"
                    elif n["name"] != "结束":
                        n["status"] = "wait"
                current = "财务审批"
            elif payload.flow_type == "trip" and payload.status == "pending":
                for n in nodes:
                    if n["name"] == "部门经理审批":
                        n["status"] = "done"
                    elif n["name"] == "HR审批":
                        n["status"] = "current"
                    elif n["name"] == "申请人发起":
                        n["status"] = "done"
                    elif n["name"] != "结束":
                        n["status"] = "wait"
                current = "HR审批"
            elif payload.status == "approved":
                for n in nodes:
                    n["status"] = "done"
                current = "结束"
            elif is_draft:
                current = "草稿"
            else:
                current = next(
                    (n["name"] for n in nodes if n.get("status") == "current"),
                    "部门经理审批",
                )

            submitted = meta.get("submitted_at") or now
            flow_no = meta.get("flow_no") or f"{payload.flow_type.upper()[:2]}-{now.strftime('%Y%m%d%H%M%S')}"
            if flow_no in existing_nos:
                continue
            row = OAFlow(
                owner_id=self.owner_id,
                flow_no=flow_no,
                title=payload.title,
                flow_type=payload.flow_type,
                applicant=payload.applicant,
                department=payload.department,
                content=payload.content,
                status=payload.status,
                scope=payload.scope,
                current_node=current,
                nodes=nodes,
                detail=payload.detail,
                attachments=payload.attachments,
                comment="",
                account_email="",
                submitted_at=submitted,
                created_at=now,
                updated_at=now,
            )
            self.db.add(row)
            existing_nos.add(flow_no)
            added += 1
        if added:
            await self.db.commit()
        else:
            await self.db.rollback()

    def _visible_todo(self, row: OAFlow) -> bool:
        return role_can_approve_flow(
            self.role,
            flow_type=row.flow_type,
            current_node=row.current_node or "",
            status=row.status or "",
        )

    def _visible_mine(self, row: OAFlow, account: str) -> bool:
        """我发起的：按 owner_id 或登录账号(手机号)精确匹配发起人。"""
        if self.owner_id and row.owner_id == self.owner_id:
            return True
        if account and _norm_account(row.account_email) == account:
            return True
        return False

    def _visible_done(self, row: OAFlow, account: str) -> bool:
        """已处理：流程已完结(通过/驳回)；若带账号标记则仅展示与自己相关的。"""
        if (row.status or "") not in ("approved", "rejected"):
            return False
        if not account:
            return True
        return (
            _norm_account(row.account_email) == account
            or (bool(row.owner_id) and row.owner_id == self.owner_id)
            or "已处理" in (row.comment or "")
        )

    async def list_flows(
        self,
        *,
        page: int = 1,
        page_size: int = 10,
        scope: str | None = "todo",
        flow_type: str | None = None,
        status: str | None = None,
        keyword: str | None = None,
        account_email: str | None = None,
    ) -> OAListData:
        await self.ensure_seed()
        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)
        account = _norm_account(account_email)

        rows = (
            await self.db.scalars(
                select(OAFlow).where(self._owner_clause()).order_by(OAFlow.submitted_at.desc())
            )
        ).all()

        def match_filters(row: OAFlow) -> bool:
            if flow_type and row.flow_type != flow_type:
                return False
            if status and row.status != status:
                return False
            if keyword:
                like = keyword.strip().lower()
                blob = f"{row.title}{row.applicant}{row.flow_no}".lower()
                if like not in blob:
                    return False
            return True

        filtered = [r for r in rows if match_filters(r)]

        todo_items = [r for r in filtered if self._visible_todo(r)]
        mine_items = [r for r in filtered if self._visible_mine(r, account)]
        done_items = [r for r in filtered if self._visible_done(r, account)]
        cc_items = [r for r in filtered if r.scope == "cc"]

        counts = {
            "todo": len(todo_items),
            "mine": len(mine_items),
            "done": len(done_items),
            "cc": len(cc_items),
        }

        scope_key = (scope or "todo").strip().lower()
        if scope_key == "mine":
            scoped = mine_items
        elif scope_key == "done":
            scoped = done_items
        elif scope_key == "cc":
            scoped = cc_items
        else:
            scoped = todo_items

        total = len(scoped)
        start = (page - 1) * page_size
        page_rows = scoped[start : start + page_size]

        return OAListData(
            items=[OAFlowOut.model_validate(r) for r in page_rows],
            total=int(total),
            page=page,
            page_size=page_size,
            counts=counts,
        )

    async def get_flow(self, flow_id: int, account_email: str | None = None) -> OAFlowOut | None:
        _ = account_email
        row = await self.db.scalar(
            select(OAFlow).where(OAFlow.id == flow_id)
        )
        if not row:
            return None
        return OAFlowOut.model_validate(row)

    async def create_flow(self, payload: OAFlowCreate) -> OAFlowOut:
        if not has_permission(self.role, "oa:create"):
            raise HTTPException(status_code=403, detail="当前角色无权发起审批")

        now = datetime.now(timezone.utc)
        flow_no = f"{payload.flow_type.upper()[:2]}-{now.strftime('%Y%m%d%H%M%S')}"
        is_draft = payload.status == "draft"
        account = _norm_account(payload.account_email)
        nodes = nodes_for_flow_type(payload.flow_type, draft=is_draft)
        row = OAFlow(
            owner_id=self.owner_id,
            flow_no=flow_no,
            title=payload.title,
            flow_type=payload.flow_type,
            applicant=payload.applicant,
            department=payload.department,
            content=payload.content,
            status=payload.status,
            # 正式提交也归「我发起的」；待办由角色+当前节点过滤
            scope="mine",
            current_node="草稿" if is_draft else "部门经理审批",
            nodes=nodes,
            detail=payload.detail,
            attachments=payload.attachments,
            comment="",
            account_email=account,
            submitted_at=now,
            created_at=now,
            updated_at=now,
        )
        self.db.add(row)
        await self.db.commit()
        await self.db.refresh(row)
        # 提交审批 → 通知当前节点的审批角色（实时通知）
        if not is_draft:
            await notification_service.notify_new_flow(self.db, row)
            await self.db.commit()
        return OAFlowOut.model_validate(row)

    async def act_flow(
        self, flow_id: int, payload: OAAction, account_email: str | None = None
    ) -> OAFlowOut | None:
        _ = account_email
        row = await self.db.scalar(
            select(OAFlow).where(OAFlow.id == flow_id)
        )
        if not row:
            return None

        if not role_can_approve_flow(
            self.role,
            flow_type=row.flow_type,
            current_node=row.current_node or "",
            status=row.status or "",
        ):
            raise HTTPException(
                status_code=403,
                detail="当前角色无权审批该单据（节点或类型不匹配）",
            )

        nodes = list(row.nodes or [])
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        note = (payload.comment or "").strip()

        if payload.action == "approve":
            advanced = False
            for i, node in enumerate(nodes):
                if node.get("status") == "current":
                    node["status"] = "done"
                    if i + 1 < len(nodes):
                        nodes[i + 1]["status"] = (
                            "current" if nodes[i + 1]["name"] != "结束" else "done"
                        )
                        if nodes[i + 1]["name"] == "结束":
                            for j in range(i + 1, len(nodes)):
                                nodes[j]["status"] = "done"
                            row.status = "approved"
                            row.scope = "done"
                            row.current_node = "结束"
                        else:
                            row.current_node = nodes[i + 1]["name"]
                            row.scope = "todo"
                    else:
                        row.status = "approved"
                        row.scope = "done"
                        row.current_node = "结束"
                    advanced = True
                    break
            if not advanced:
                row.status = "approved"
                row.scope = "done"
                row.current_node = "结束"
            row.comment = f"[{stamp}] 同意" + (f"：{note}" if note else "")
        elif payload.action == "reject":
            for node in nodes:
                if node.get("status") == "current":
                    node["status"] = "rejected"
                    break
            row.status = "rejected"
            row.scope = "done"
            row.current_node = "已驳回"
            row.comment = f"[{stamp}] 驳回" + (f"：{note}" if note else "")
        elif payload.action == "transfer":
            target = (payload.transfer_to or "").strip() or "指定审批人"
            row.status = "pending"
            row.scope = "todo"
            row.current_node = f"转交至{target}"
            row.comment = f"[{stamp}] 转交至 {target}" + (f"：{note}" if note else "")
            detail = dict(row.detail or {})
            detail["transfer_to"] = target
            detail["transferred_at"] = stamp
            row.detail = detail

        row.nodes = nodes
        row.updated_at = datetime.now(timezone.utc)
        await self.db.commit()
        await self.db.refresh(row)
        # 审批动作 → 通知发起人结果；流转则通知下一审批角色
        await notification_service.notify_flow_action(
            self.db, row, payload.action, self.role
        )
        await self.db.commit()
        return OAFlowOut.model_validate(row)

    async def delete_flow(self, flow_id: int, account_email: str | None = None) -> bool:
        account = _norm_account(account_email)
        row = await self.db.scalar(
            select(OAFlow).where(OAFlow.id == flow_id)
        )
        if not row:
            return False
        if not has_permission(self.role, "*"):
            is_owner = (
                (bool(row.owner_id) and row.owner_id == self.owner_id)
                or (bool(account) and _norm_account(row.account_email) == account)
            )
            if not is_owner:
                raise HTTPException(status_code=403, detail="只能删除自己发起的审批单")
        await self.db.delete(row)
        await self.db.commit()
        return True
