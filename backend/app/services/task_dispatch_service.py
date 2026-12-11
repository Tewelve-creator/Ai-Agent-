"""任务派发总线：派发 → 站内信 → 领取 → 办理 → 完成 / 超时改派。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import demo_account_meta, owner_id_for_demo_account, owner_id_for_phone
from app.core.timefmt import to_cn_label, to_iso_utc, utcnow
from app.models.email import Email
from app.models.workflow import TaskDispatch
from app.services.meeting_invite_service import demo_staff_owner_ids

VALID_STATUS = {
    "dispatched",
    "claimed",
    "in_progress",
    "in_review",
    "returned",
    "done",
    "rejected",
    "cancelled",
    "expired",
}

_EVENT_TEXT = {
    "create": "已交办",
    "claim": "已接收",
    "in_progress": "开始办理",
    "in_review": "已提交验收",
    "returned": "已退回修改",
    "done": "验收通过，任务完成",
    "rejected": "已驳回",
    "cancelled": "已取消",
    "expired": "已超时",
    "reassign": "已改派",
    "urge": "催办提醒",
}


def _utcnow() -> datetime:
    return utcnow()


def _fmt_short(iso: str | None) -> str:
    return to_cn_label(iso)


def build_timeline(row: TaskDispatch) -> list[dict[str, Any]]:
    """事单会话流：系统事件 + 交办说明 + 留言（围绕这件事，不是自由 IM）。"""
    extra = dict(row.extra or {})
    items: list[dict[str, Any]] = []

    created = to_iso_utc(row.created_at)
    due_txt = _fmt_short(to_iso_utc(row.due_at))
    items.append(
        {
            "id": f"sys_create_{row.id}",
            "side": "system",
            "actor": "system",
            "actor_label": "系统",
            "kind": "event",
            "text": f"交办给 {row.assignee_label or '经办'} · 截止 {due_txt or '-'}",
            "at": created,
            "at_label": _fmt_short(created),
        }
    )

    if (row.description or "").strip():
        items.append(
            {
                "id": f"boss_brief_{row.id}",
                "side": "boss",
                "actor": "boss",
                "actor_label": row.dispatcher_label or "上级",
                "kind": "brief",
                "text": row.description.strip(),
                "at": created,
                "at_label": _fmt_short(created),
            }
        )

    for i, ev in enumerate(extra.get("events") or []):
        if not isinstance(ev, dict):
            continue
        etype = str(ev.get("type") or "")
        if etype == "create":
            continue  # 已有系统条
        note = str(ev.get("note") or "").strip()
        label = _EVENT_TEXT.get(etype, etype or "更新")
        text = f"{label}" + (f"：{note}" if note else "")
        if etype == "reassign" and ev.get("to"):
            text = f"已改派给 {ev.get('to')}"
        actor = "staff" if etype in {"claim", "in_progress", "in_review"} else (
            "system" if etype in {"expired"} else "boss"
        )
        if etype == "urge":
            actor = "boss"
        at = str(ev.get("at") or "")
        items.append(
            {
                "id": f"ev_{i}_{etype}",
                "side": actor,
                "actor": actor,
                "actor_label": str(ev.get("by_label") or ("系统" if actor == "system" else ("经办" if actor == "staff" else "上级"))),
                "kind": "event",
                "text": text,
                "at": at,
                "at_label": _fmt_short(at),
            }
        )

    for i, msg in enumerate(extra.get("messages") or []):
        if not isinstance(msg, dict):
            continue
        text = str(msg.get("text") or "").strip()
        meeting = msg.get("meeting") if isinstance(msg.get("meeting"), dict) else None
        kind = str(msg.get("kind") or ("meeting" if meeting else "chat")).strip().lower()
        if kind != "meeting" and not text:
            continue
        actor = str(msg.get("actor") or "boss")
        if actor not in {"boss", "staff", "ai", "system"}:
            actor = "boss"
        at = str(msg.get("at") or "")
        item: dict[str, Any] = {
            "id": str(msg.get("id") or f"msg_{i}"),
            "side": actor,
            "actor": actor,
            "actor_label": str(msg.get("actor_label") or ("AI" if actor == "ai" else "同事")),
            "kind": "meeting" if kind == "meeting" else "chat",
            "text": text
            or (
                f"邀请参加视频会议 {meeting.get('meeting_code')}"
                if meeting and meeting.get("meeting_code")
                else "分享了一个视频会议"
            ),
            "at": at,
            "at_label": _fmt_short(at),
        }
        if kind == "meeting" and meeting:
            item["meeting"] = {
                "meeting_code": str(meeting.get("meeting_code") or "").strip(),
                "join_url": str(meeting.get("join_url") or "").strip(),
                "room_name": str(meeting.get("room_name") or "").strip(),
                "title": str(meeting.get("title") or "").strip() or "视频会议",
                "start_at": str(meeting.get("start_at") or "").strip(),
                "end_at": str(meeting.get("end_at") or "").strip(),
                "event_id": meeting.get("event_id"),
            }
        items.append(item)

    items.sort(key=lambda x: x.get("at") or "")
    return items


def dispatch_to_dict(row: TaskDispatch) -> dict[str, Any]:
    overdue = False
    if row.due_at and row.status in {"dispatched", "claimed", "in_progress", "in_review", "returned"}:
        due = row.due_at
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        overdue = due < _utcnow()
    return {
        "id": row.id,
        "dispatcher_id": row.dispatcher_id,
        "dispatcher_label": row.dispatcher_label,
        "assignee_label": row.assignee_label,
        "assignee_owner_id": row.assignee_owner_id or None,
        "title": row.title,
        "description": row.description,
        "status": row.status,
        "priority": row.priority,
        "email_id": row.email_id,
        "workflow_id": row.workflow_id,
        "workflow_run_task_id": row.workflow_run_task_id,
        "notify_email_id": row.notify_email_id,
        "due_at": to_iso_utc(row.due_at),
        "claimed_at": to_iso_utc(row.claimed_at),
        "finished_at": to_iso_utc(row.finished_at),
        "overdue": overdue,
        "is_announce": bool((row.extra or {}).get("is_announce")),
        "task_kind": str((row.extra or {}).get("task_kind") or (row.extra or {}).get("demo_kind") or ""),
        "extra": dict(row.extra or {}),
        "timeline": build_timeline(row),
        "created_at": to_iso_utc(row.created_at),
        "updated_at": to_iso_utc(row.updated_at),
        "state_machine": ["dispatched", "claimed", "in_progress", "in_review", "done"],
    }


async def create_dispatch(
    db: AsyncSession,
    *,
    dispatcher_id: str,
    dispatcher_label: str,
    title: str,
    description: str = "",
    assignee_label: str = "",
    assignee_owner_id: str = "",
    priority: str = "normal",
    email_id: int | None = None,
    workflow_id: str | None = None,
    due_hours: float = 4,
    mailbox: str = "",
    extra_patch: dict[str, Any] | None = None,
    commit: bool = True,
) -> TaskDispatch:
    now = _utcnow()
    due = now + timedelta(hours=max(due_hours, 0.1))
    extra: dict[str, Any] = {
        "bus": "task_dispatch",
        "version": 2,
        "events": [
            {
                "at": to_iso_utc(now),
                "type": "create",
                "by": dispatcher_id,
                "by_label": (dispatcher_label or "主管").strip()[:40],
            }
        ],
        "messages": [],
    }
    if extra_patch:
        extra.update(extra_patch)
    row = TaskDispatch(
        id=f"td_{uuid4().hex[:12]}",
        dispatcher_id=dispatcher_id,
        dispatcher_label=(dispatcher_label or "主管").strip()[:120],
        assignee_label=(assignee_label or "一线专员").strip()[:120],
        assignee_owner_id=(assignee_owner_id or "").strip(),
        title=(title or "未命名任务").strip()[:300],
        description=(description or "").strip(),
        status="dispatched",
        priority=priority if priority in {"low", "normal", "high"} else "normal",
        email_id=email_id,
        workflow_id=workflow_id or None,
        due_at=due,
        extra=extra,
    )
    db.add(row)
    await db.flush()

    # 站内任务信：写入经办人的收件箱，作为派发投递通道。
    marker = (
        f"\n\n---\n[AI办公·任务派发] dispatch_id={row.id} "
        f"status=dispatched due_at={to_iso_utc(due) or ''}\n"
        "请在移动编排器领取任务后办理。"
    )
    body = (row.description or "请尽快处理。") + marker
    mail = Email(
        owner_id=(assignee_owner_id or dispatcher_id),
        subject=f"【待办】{row.title}"[:500],
        sender=row.dispatcher_label or "任务总线",
        recipients=row.assignee_label or "assignee",
        body=body,
        status="unread",
        folder="inbox",
        category="task_dispatch",
        snippet=f"派发给 {row.assignee_label} · 截止 {due.strftime('%m-%d %H:%M')}",
        source="system",
        mailbox=(mailbox or "").strip(),
        received_at=now,
    )
    db.add(mail)
    await db.flush()
    row.notify_email_id = mail.id
    if commit:
        await db.commit()
        await db.refresh(row)
    return row


async def broadcast_announce_task(
    db: AsyncSession,
    *,
    dispatcher_id: str,
    dispatcher_label: str = "",
    title: str = "",
    description: str = "",
    priority: str = "high",
    due_hours: float = 8,
    scope: str = "all_demo_staff",
    target_owner_ids: list[str] | None = None,
    task_kind: str = "announce",
    workflow_id: str | None = None,
) -> dict[str, Any]:
    """上级按范围下发：全体下属各收一条；可指定 target 做单独下发。"""
    from_id = (dispatcher_id or "").strip()
    label = (dispatcher_label or "上级").strip()[:120] or "上级"
    kind = (task_kind or "announce").strip().lower()
    if kind not in {"announce", "assign", "followup", "urgent"}:
        kind = "announce"
    is_announce = kind == "announce"
    wf_id = (workflow_id or "").strip() or None
    defaults = {
        "announce": ("全体通告任务", "上级下发的通告任务，请尽快领取并办理。"),
        "assign": ("工作交办", "请按说明办理并及时回传进展。"),
        "followup": ("跟进催办", "请尽快跟进本事项并反馈结果。"),
        "urgent": ("紧急事项", "紧急任务，请优先处理并同步进展。"),
    }
    default_title, default_desc = defaults[kind]
    task_title = (title or "").strip() or default_title
    task_desc = (description or "").strip() or default_desc
    pri = priority if priority in {"low", "normal", "high"} else (
        "high" if kind in {"announce", "urgent", "followup"} else "normal"
    )

    targets: list[str] = []
    if target_owner_ids:
        targets.extend(str(x).strip() for x in target_owner_ids if str(x).strip())
    scope_norm = (scope or "").strip().lower()
    if scope_norm in {"all_demo_staff", "all_staff", "demo", "all"}:
        targets.extend(demo_staff_owner_ids())

    uniq: list[str] = []
    seen: set[str] = set()
    for tid in targets:
        if tid == from_id or tid in seen:
            continue
        seen.add(tid)
        uniq.append(tid)
    if not uniq and scope_norm in {"all_demo_staff", "all_staff", "demo", "all", ""}:
        uniq = [x for x in demo_staff_owner_ids() if x != from_id]

    batch_id = f"ab_{uuid4().hex[:10]}"
    created: list[dict[str, Any]] = []

    staff_meta = demo_account_meta("staff")
    default_staff_label = staff_meta.get("name") or "演示下属"
    label_by_id = {
        str(item["owner_id"]): str(item["label"])
        for item in list_issue_targets()
    }

    for tid in uniq:
        assignee_label = label_by_id.get(tid) or default_staff_label
        row = await create_dispatch(
            db,
            dispatcher_id=from_id,
            dispatcher_label=label,
            title=task_title,
            description=task_desc,
            assignee_label=assignee_label,
            assignee_owner_id=tid,
            priority=pri,
            due_hours=due_hours,
            workflow_id=wf_id,
            extra_patch={
                "is_announce": is_announce,
                "demo_kind": kind,
                "task_kind": kind,
                "announce_batch_id": batch_id,
                "issue_batch_id": batch_id,
                "announce_scope": scope_norm[:40] or "custom",
                "issue_scope": "all" if len(uniq) > 1 or scope_norm in {"all", "all_demo_staff", "all_staff", "demo"} else "one",
                "linked_workflow_id": wf_id,
            },
            commit=False,
        )
        created.append(dispatch_to_dict(row))

    await db.commit()
    return {
        "batch_id": batch_id,
        "title": task_title,
        "task_kind": kind,
        "workflow_id": wf_id,
        "target_count": len(created),
        "targets": uniq,
        "items": created,
    }


def list_issue_targets(*, exclude_owner_id: str = "") -> list[dict[str, Any]]:
    """上级下发可选经办人：演示下属 + 已进入 RBAC 用户目录的非管理员账号。"""
    from app.services import rbac_assignment

    staff = demo_account_meta("staff")
    oid = owner_id_for_demo_account("staff")
    items = [
        {
            "owner_id": oid,
            "label": staff.get("name") or "小李专员",
            "title": staff.get("title") or "销售专员",
            "hint": "小程序演示下属",
            "demo_key": "staff",
        }
    ]
    seen = {oid}
    for user in rbac_assignment.list_users():
        phone = str(user.get("phone") or "").strip()
        role = str(user.get("role") or user.get("last_role") or "employee")
        if not phone or role == "admin":
            continue
        owner_id = owner_id_for_phone(phone)
        if owner_id in seen:
            continue
        seen.add(owner_id)
        role_label = str(user.get("role_label") or user.get("last_role_label") or "员工")
        items.append(
            {
                "owner_id": owner_id,
                "label": f"用户{phone[-4:]}",
                "title": role_label,
                "hint": f"手机号 {phone[:3]}****{phone[-4:]}",
                "demo_key": "",
            }
        )
    excluded = (exclude_owner_id or "").strip()
    return [item for item in items if str(item["owner_id"]) != excluded]


async def bind_workflow_run_to_dispatches(
    db: AsyncSession,
    *,
    dispatch_ids: list[str],
    workflow_id: str,
    workflow_run_task_id: str,
    workflow_name: str = "",
) -> list[dict[str, Any]]:
    """把工作流 run 写回交办行，便于详情跳转。"""
    wf = (workflow_id or "").strip()
    task = (workflow_run_task_id or "").strip()
    updated: list[dict[str, Any]] = []
    for did in dispatch_ids:
        row = await db.get(TaskDispatch, did)
        if row is None:
            continue
        row.workflow_id = wf or row.workflow_id
        row.workflow_run_task_id = task or None
        extra = dict(row.extra or {})
        extra["linked_workflow_id"] = wf
        extra["linked_workflow_run_task_id"] = task
        if workflow_name:
            extra["linked_workflow_name"] = workflow_name[:120]
        row.extra = extra
        updated.append(dispatch_to_dict(row))
    await db.commit()
    return updated


async def list_dispatches(
    db: AsyncSession,
    *,
    owner_id: str,
    box: str = "inbox",
    limit: int = 30,
) -> list[TaskDispatch]:
    """box: dispatched=我派发的 / inbox=待领取 / active=我处理中 / all"""
    limit = min(max(limit, 1), 80)
    await _mark_expired(db, owner_id=owner_id)

    q = select(TaskDispatch).order_by(TaskDispatch.created_at.desc()).limit(limit)
    if box == "dispatched":
        q = q.where(TaskDispatch.dispatcher_id == owner_id)
    elif box == "inbox":
        q = q.where(
            TaskDispatch.status == "dispatched",
            or_(
                TaskDispatch.assignee_owner_id == "",
                TaskDispatch.assignee_owner_id == owner_id,
            ),
        )
    elif box == "active":
        q = q.where(
            TaskDispatch.assignee_owner_id == owner_id,
            TaskDispatch.status.in_(("claimed", "in_progress", "in_review", "returned")),
        )
    else:
        q = q.where(
            or_(
                TaskDispatch.dispatcher_id == owner_id,
                TaskDispatch.assignee_owner_id == owner_id,
                TaskDispatch.assignee_owner_id == "",
            )
        )
    rows = list((await db.scalars(q)).all())
    migrated = False
    for row in rows:
        extra = dict(row.extra or {})
        version = extra.get("version")
        if row.status == "in_review" and (not isinstance(version, (int, float)) or version < 2):
            row.status = "in_progress"
            extra["version"] = 2
            row.extra = extra
            migrated = True
    if migrated:
        await db.commit()
    return rows


async def get_dispatch(
    db: AsyncSession, *, dispatch_id: str, owner_id: str
) -> TaskDispatch | None:
    row = await db.get(TaskDispatch, dispatch_id)
    if row is None:
        return None
    allowed = row.dispatcher_id == owner_id or row.assignee_owner_id in ("", owner_id)
    if not allowed:
        return None
    extra = dict(row.extra or {})
    version = extra.get("version")
    if row.status == "in_review" and (not isinstance(version, (int, float)) or version < 2):
        row.status = "in_progress"
        extra["version"] = 2
        row.extra = extra
        await db.commit()
        await db.refresh(row)
    return row


async def claim_dispatch(
    db: AsyncSession, *, dispatch_id: str, owner_id: str, actor_label: str = ""
) -> tuple[str, TaskDispatch | None]:
    row = await db.get(TaskDispatch, dispatch_id)
    if row is None:
        return "not_found", None
    if row.status != "dispatched":
        if row.assignee_owner_id == owner_id:
            return "already_claimed", row
        return "not_claimable", row
    if row.assignee_owner_id and row.assignee_owner_id != owner_id:
        return "forbidden", row

    row.status = "claimed"
    row.assignee_owner_id = owner_id
    row.claimed_at = _utcnow()
    if actor_label:
        row.assignee_label = actor_label[:120]
    extra = dict(row.extra or {})
    events = list(extra.get("events") or [])
    events.append(
        {
            "at": to_iso_utc(_utcnow()),
            "type": "claim",
            "by": owner_id,
            "by_label": (actor_label or row.assignee_label or "经办")[:40],
        }
    )
    extra["events"] = events[-20:]
    row.extra = extra
    if row.notify_email_id:
        mail = await db.get(Email, row.notify_email_id)
        if mail is not None and mail.owner_id == owner_id:
            mail.status = "read"
    await db.commit()
    await db.refresh(row)
    return "claimed", row


async def transition_dispatch(
    db: AsyncSession,
    *,
    dispatch_id: str,
    owner_id: str,
    to_status: str,
    workflow_run_task_id: str | None = None,
    note: str = "",
    actor_label: str = "",
) -> tuple[str, TaskDispatch | None]:
    row = await db.get(TaskDispatch, dispatch_id)
    if row is None:
        return "not_found", None
    is_dispatcher = row.dispatcher_id == owner_id
    is_assignee = row.assignee_owner_id == owner_id
    rules = {
        "in_progress": ({"claimed", "returned"}, "assignee"),
        "in_review": ({"in_progress"}, "assignee"),
        "done": ({"in_review"}, "dispatcher"),
        "returned": ({"in_review"}, "dispatcher"),
        "rejected": ({"dispatched", "claimed", "in_progress", "in_review", "returned"}, "dispatcher"),
        "cancelled": ({"dispatched", "claimed", "in_progress", "in_review", "returned", "expired"}, "dispatcher"),
    }
    rule = rules.get(to_status)
    if rule is None:
        return "invalid_transition", row
    from_statuses, required_actor = rule
    if (required_actor == "dispatcher" and not is_dispatcher) or (
        required_actor == "assignee" and not is_assignee
    ):
        return "forbidden", row
    if row.status not in from_statuses:
        return "invalid_transition", row

    row.status = to_status
    if workflow_run_task_id:
        row.workflow_run_task_id = workflow_run_task_id
    if to_status in {"done", "rejected", "cancelled"}:
        row.finished_at = _utcnow()
    elif to_status in {"in_progress", "returned"}:
        row.finished_at = None
    is_boss = is_dispatcher
    label = (actor_label or (row.dispatcher_label if is_boss else row.assignee_label) or "")[:40]
    extra = dict(row.extra or {})
    events = list(extra.get("events") or [])
    events.append(
        {
            "at": to_iso_utc(_utcnow()),
            "type": to_status,
            "by": owner_id,
            "by_label": label,
            "note": note[:200],
        }
    )
    extra["events"] = events[-40:]
    row.extra = extra
    await db.commit()
    await db.refresh(row)
    return "ok", row


async def post_dispatch_message(
    db: AsyncSession,
    *,
    dispatch_id: str,
    owner_id: str,
    text: str,
    actor_role: str = "",
    actor_label: str = "",
    kind: str = "chat",
    meeting: dict[str, Any] | None = None,
) -> tuple[str, TaskDispatch | None]:
    """事单内留言 / 催办 / 会议分享（写入 extra.messages 或 events）。"""
    row = await db.get(TaskDispatch, dispatch_id)
    if row is None:
        return "not_found", None
    if row.dispatcher_id != owner_id and row.assignee_owner_id not in ("", owner_id):
        return "forbidden", None

    kind_norm = (kind or "chat").strip().lower()
    body = (text or "").strip()
    meeting_payload: dict[str, Any] | None = None

    if kind_norm == "meeting":
        raw = meeting if isinstance(meeting, dict) else {}
        code = str(raw.get("meeting_code") or "").strip()
        join_url = str(raw.get("join_url") or "").strip()
        if not code and not join_url:
            return "bad_meeting", row
        if not code:
            # demo：无号时生成 9 位会议号
            code = f"{uuid4().int % 10**9:09d}"
        if not join_url:
            join_url = f"/calendar?tab=video&code={code}"
        meeting_payload = {
            "meeting_code": code,
            "join_url": join_url,
            "room_name": str(raw.get("room_name") or f"demo_{code}").strip()[:120],
            "title": str(raw.get("title") or "视频对齐会").strip()[:200] or "视频对齐会",
            "start_at": str(raw.get("start_at") or "").strip()[:64],
            "end_at": str(raw.get("end_at") or "").strip()[:64],
            "event_id": raw.get("event_id"),
        }
        if not body:
            body = f"请参加视频会议，会议号 {code}"
    elif not body:
        return "empty", row

    if len(body) > 500:
        body = body[:500]

    is_boss = row.dispatcher_id == owner_id
    # 角色由登录账号与任务关系决定，不能信任前端传入的 actor_role。
    role = "boss" if is_boss else "staff"
    label = (actor_label or (row.dispatcher_label if role == "boss" else row.assignee_label) or "同事")[
        :40
    ]
    now = to_iso_utc(_utcnow())
    extra = dict(row.extra or {})

    if kind_norm == "urge" and is_boss:
        events = list(extra.get("events") or [])
        events.append(
            {
                "at": now,
                "type": "urge",
                "by": owner_id,
                "by_label": label,
                "note": body,
            }
        )
        extra["events"] = events[-40:]
    else:
        messages = list(extra.get("messages") or [])
        msg: dict[str, Any] = {
            "id": f"m_{uuid4().hex[:10]}",
            "at": now,
            "actor": role,
            "actor_label": label,
            "text": body,
            "kind": "meeting" if meeting_payload else "chat",
        }
        if meeting_payload:
            msg["meeting"] = meeting_payload
        messages.append(msg)
        extra["messages"] = messages[-80:]

    row.extra = extra
    await db.commit()
    await db.refresh(row)
    return "ok", row

async def reassign_dispatch(
    db: AsyncSession,
    *,
    dispatch_id: str,
    owner_id: str,
    new_assignee_label: str,
    new_assignee_owner_id: str = "",
    extend_hours: float = 2,
) -> tuple[str, TaskDispatch | None]:
    row = await db.get(TaskDispatch, dispatch_id)
    if row is None:
        return "not_found", None
    if row.dispatcher_id != owner_id:
        return "forbidden", row

    old_notify_email_id = row.notify_email_id
    row.assignee_label = (new_assignee_label or row.assignee_label)[:120]
    row.assignee_owner_id = (new_assignee_owner_id or "").strip()
    row.status = "dispatched"
    row.claimed_at = None
    row.finished_at = None
    row.due_at = _utcnow() + timedelta(hours=max(extend_hours, 0.1))
    row.priority = "high"
    extra = dict(row.extra or {})
    events = list(extra.get("events") or [])
    events.append(
        {
            "at": to_iso_utc(_utcnow()),
            "type": "reassign",
            "by": owner_id,
            "to": row.assignee_label,
        }
    )
    extra["events"] = events[-20:]
    row.extra = extra

    if old_notify_email_id:
        old_mail = await db.get(Email, old_notify_email_id)
        if old_mail is not None:
            old_mail.status = "archived"
    now = _utcnow()
    marker = (
        f"\n\n---\n[AI办公·任务改派] dispatch_id={row.id} "
        f"status=dispatched due_at={to_iso_utc(row.due_at) or ''}\n"
        "请进入任务交办接收并办理。"
    )
    mail = Email(
        owner_id=row.assignee_owner_id or row.dispatcher_id,
        subject=f"【改派待办】{row.title}"[:500],
        sender=row.dispatcher_label or "任务总线",
        recipients=row.assignee_label or "assignee",
        body=(row.description or "请尽快处理。") + marker,
        status="unread",
        folder="inbox",
        category="task_dispatch",
        snippet=f"改派给 {row.assignee_label} · 截止 {row.due_at.strftime('%m-%d %H:%M')}",
        source="system",
        mailbox="",
        received_at=now,
    )
    db.add(mail)
    await db.flush()
    row.notify_email_id = mail.id
    await db.commit()
    await db.refresh(row)
    return "ok", row


async def _mark_expired(db: AsyncSession, *, owner_id: str) -> int:
    now = _utcnow()
    rows = await db.scalars(
        select(TaskDispatch).where(
            TaskDispatch.dispatcher_id == owner_id,
            TaskDispatch.status.in_(("dispatched", "claimed", "in_progress", "in_review", "returned")),
            TaskDispatch.due_at.is_not(None),
            TaskDispatch.due_at < now,
        )
    )
    n = 0
    for row in rows.all():
        row.status = "expired"
        extra = dict(row.extra or {})
        events = list(extra.get("events") or [])
        events.append({"at": to_iso_utc(now), "type": "expired", "by": "system"})
        extra["events"] = events[-20:]
        row.extra = extra
        n += 1
    if n:
        await db.commit()
    return n
