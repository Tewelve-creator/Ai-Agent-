"""站内通知服务：审批事件服务端落库，按 owner/角色分发并实时推送到 WebSocket。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import (
    ROLE_ADMIN,
    ROLE_DEPT_MANAGER,
    ROLE_EMPLOYEE,
    ROLE_FINANCE,
    ROLE_HR,
    normalize_role,
)
from app.models.notification import AppNotification
from app.services.realtime_hub import hub

# 审批节点 → 接收角色
_NODE_ROLE = {
    "部门经理审批": ROLE_DEPT_MANAGER,
    "HR审批": ROLE_HR,
    "财务审批": ROLE_FINANCE,
    "总经理审批": ROLE_ADMIN,
}


def role_for_node(node: str) -> str | None:
    node = (node or "").strip()
    return _NODE_ROLE.get(node)


def to_client_payload(row: AppNotification) -> dict:
    """通知的下发结构：HTTP 列表与 WebSocket 推送共用，保证前端字段一致。"""
    created = row.created_at
    return {
        "id": f"srv-{row.id}",
        "title": row.title,
        "desc": row.body,
        "body": row.body,
        "kind": row.kind,
        "link": row.link,
        "flow_id": row.flow_id,
        "read": bool(row.read),
        "time": created.strftime("%H:%M") if created else "",
        "created_at": created.isoformat() if created else None,
    }


async def emit(
    db: AsyncSession,
    *,
    title: str,
    body: str = "",
    kind: str = "oa",
    link: str = "/oa?scope=todo",
    recipient_owner_id: str = "",
    recipient_role: str = "*",
    flow_id: int | None = None,
) -> AppNotification:
    """产生一条通知：落库后立即按 owner/角色推送到在线连接（实时）。

    通知本身独立落库，与审批主流程事务解耦；推送失败不影响主流程。
    """
    row = AppNotification(
        recipient_owner_id=(recipient_owner_id or "").strip(),
        recipient_role=(recipient_role or "*").strip() or "*",
        title=title[:200],
        body=body,
        kind=kind,
        link=link,
        flow_id=flow_id,
        read=False,
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)  # 取回 created_at（server_default）
    payload = to_client_payload(row)
    target_owner = (recipient_owner_id or "").strip()
    target_role = (recipient_role or "*").strip() or "*"
    await db.commit()
    try:
        await hub.publish_notification(
            {"type": "notification", "data": payload},
            owner_id=target_owner,
            role=target_role,
        )
    except Exception:  # 实时通道异常不得影响业务
        pass
    return row


async def notify_new_flow(db: AsyncSession, flow) -> None:
    """员工提交审批 → 通知当前节点对应的审批角色。"""
    role = role_for_node(flow.current_node or "")
    if role:
        await emit(
            db,
            title="新的审批待处理",
            body=f"{flow.applicant} 提交了「{flow.title}」，等待你审批",
            link="/oa?scope=todo",
            recipient_role=role,
            flow_id=flow.id,
        )


async def notify_flow_action(db: AsyncSession, flow, action: str, actor_role: str) -> None:
    """审批流转 → 通知发起人结果；若进入下一审批节点，通知下一审批角色。"""
    action_label = {"approve": "同意", "reject": "驳回", "transfer": "转交"}.get(action, action)
    # 发起人（按 owner_id 精确通知）
    if flow.owner_id:
        await emit(
            db,
            title=f"审批已{action_label}",
            body=f"你发起的「{flow.title}」已被{action_label}",
            link="/oa?scope=mine",
            recipient_owner_id=flow.owner_id,
            flow_id=flow.id,
        )
    # 流转到下一节点 → 通知下一审批角色
    if action == "approve" and not (flow.status in ("approved", "rejected")):
        role = role_for_node(flow.current_node or "")
        if role and role != normalize_role(actor_role):
            await emit(
                db,
                title="新的审批待处理",
                body=f"「{flow.title}」流转到「{flow.current_node}」，等待你审批",
                link="/oa?scope=todo",
                recipient_role=role,
                flow_id=flow.id,
            )


def _visible_clause(owner_id: str, role: str):
    """发给我的：精确 owner 命中，或角色广播命中我的角色，或全员广播。"""
    r = normalize_role(role)
    return or_(
        AppNotification.recipient_owner_id == owner_id,
        AppNotification.recipient_role == r,
        AppNotification.recipient_role == "*",
    )


async def list_notifications(
    db: AsyncSession, *, owner_id: str, role: str, limit: int = 50
) -> Sequence[AppNotification]:
    visible = _visible_clause(owner_id, role)
    return (
        await db.scalars(
            select(AppNotification)
            .where(visible)
            .order_by(AppNotification.created_at.desc(), AppNotification.id.desc())
            .limit(limit)
        )
    ).all()


async def unread_count(db: AsyncSession, *, owner_id: str, role: str) -> int:
    visible = _visible_clause(owner_id, role)
    return int(
        await db.scalar(
            select(func.count(AppNotification.id)).where(visible, AppNotification.read.is_(False))
        )
        or 0
    )


async def mark_read(db: AsyncSession, notification_id: int, *, owner_id: str, role: str) -> bool:
    visible = _visible_clause(owner_id, role)
    result = await db.execute(
        update(AppNotification)
        .where(AppNotification.id == notification_id, visible)
        .values(read=True)
    )
    await db.commit()
    return bool(result.rowcount)


async def mark_all_read(db: AsyncSession, *, owner_id: str, role: str) -> int:
    visible = _visible_clause(owner_id, role)
    result = await db.execute(
        update(AppNotification).where(visible, AppNotification.read.is_(False)).values(read=True)
    )
    await db.commit()
    return int(result.rowcount or 0)
