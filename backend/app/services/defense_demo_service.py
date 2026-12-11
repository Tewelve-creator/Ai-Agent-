"""答辩演示种子数据：交办多状态 + 客户邮件样例。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.email import Email
from app.models.workflow import TaskDispatch

DEMO_TAG = "defense_demo_v1"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


async def clear_defense_demo(
    db: AsyncSession,
    *,
    boss_owner_id: str,
    staff_owner_id: str = "",
) -> dict[str, int]:
    """删除双方账号下带 DEMO_TAG 的旧交办与邮件。"""
    owners = [boss_owner_id]
    if staff_owner_id:
        owners.append(staff_owner_id)

    # 交办：dispatcher 或 assignee 命中
    q = await db.scalars(select(TaskDispatch))
    removed_td = 0
    for row in q.all():
        extra = dict(row.extra or {})
        if extra.get("demo_tag") != DEMO_TAG:
            continue
        if row.dispatcher_id in owners or (row.assignee_owner_id and row.assignee_owner_id in owners):
            await db.delete(row)
            removed_td += 1

    mail_q = await db.scalars(
        select(Email).where(
            Email.owner_id.in_(owners),
            Email.category.in_(
                (
                    "defense_demo_customer",
                    "defense_demo_draft",
                    "task_dispatch",
                )
            ),
        )
    )
    removed_mail = 0
    for mail in mail_q.all():
        # 仅删明确标记的演示邮件；task_dispatch 仅删带标记的
        snippet = mail.snippet or ""
        body = mail.body or ""
        if mail.category in {"defense_demo_customer", "defense_demo_draft"} or DEMO_TAG in body or DEMO_TAG in snippet:
            await db.delete(mail)
            removed_mail += 1

    await db.commit()
    return {"dispatches": removed_td, "emails": removed_mail}


async def seed_defense_demo(
    db: AsyncSession,
    *,
    boss_owner_id: str,
    staff_owner_id: str = "",
    boss_label: str = "王主管",
    staff_label: str = "小李专员",
    replace: bool = True,
) -> dict[str, Any]:
    """灌入答辩可用样例。staff_owner_id 为空时任务对当前账号可见（PC 单账号演示）。"""
    if replace:
        cleared = await clear_defense_demo(
            db, boss_owner_id=boss_owner_id, staff_owner_id=staff_owner_id
        )
    else:
        cleared = {"dispatches": 0, "emails": 0}

    now = _utcnow()
    # PC 单账号演示：未传下属 id 时，经办绑定到上级本人，保证各 Tab 都能看见
    staff_id = (staff_owner_id or "").strip() or boss_owner_id
    created: list[dict[str, Any]] = []

    scenarios: list[dict[str, Any]] = [
        {
            "key": "inbox_quote",
            "title": "跟进华东·星河科技询价，今日回传要点",
            "description": (
                "交办原话：今天务必让小李跟进华东报价，4小时内回传。\n"
                "客户：深圳星河科技 · 约 30 席标准版。\n"
                "请核对折扣、交付周期，并在事单里回一句进展。"
            ),
            "status": "dispatched",
            "priority": "high",
            "due_hours": 4,
            "assignee_owner_id": staff_id,
            "events": [
                {
                    "at": _iso(now - timedelta(minutes=40)),
                    "type": "create",
                    "by": boss_owner_id,
                    "by_label": boss_label,
                }
            ],
            "messages": [
                {
                    "id": f"m_{uuid4().hex[:8]}",
                    "at": _iso(now - timedelta(minutes=38)),
                    "actor": "boss",
                    "actor_label": boss_label,
                    "text": "优先对齐折扣与本月能否上线，别空口承诺。",
                }
            ],
        },
        {
            "key": "inbox_contract",
            "title": "周五前补齐合同附件（营业执照+授权书）",
            "description": "法务催了两次，请今天联系客户补齐扫描件，上传后在事单留言。",
            "status": "dispatched",
            "priority": "normal",
            "due_hours": 48,
            "assignee_owner_id": staff_id,
            "events": [
                {
                    "at": _iso(now - timedelta(hours=2)),
                    "type": "create",
                    "by": boss_owner_id,
                    "by_label": boss_label,
                }
            ],
            "messages": [],
        },
        {
            "key": "claimed_brief",
            "title": "更新本周销售简报（华东+华南）",
            "description": "周五例会要用，请按模板补齐成交/在谈/风险三列。",
            "status": "claimed",
            "priority": "normal",
            "due_hours": 24,
            "assignee_owner_id": staff_id,
            "claimed_at": now - timedelta(hours=1),
            "events": [
                {
                    "at": _iso(now - timedelta(hours=3)),
                    "type": "create",
                    "by": boss_owner_id,
                    "by_label": boss_label,
                },
                {
                    "at": _iso(now - timedelta(hours=1)),
                    "type": "claim",
                    "by": staff_id or boss_owner_id,
                    "by_label": staff_label,
                },
            ],
            "messages": [
                {
                    "id": f"m_{uuid4().hex[:8]}",
                    "at": _iso(now - timedelta(minutes=50)),
                    "actor": "staff",
                    "actor_label": staff_label,
                    "text": "已接收，下午把华南在谈客户补上。",
                }
            ],
        },
        {
            "key": "review_reply",
            "title": "办理中：起草星河科技询价正式回复",
            "description": (
                "请基于邮件草稿改一版对外回复：\n"
                "1）30 席折扣口径\n2）开通周期\n3）华东实施资源说明\n"
                "改完在事单留言，我再审一版。"
            ),
            "status": "in_review",
            "priority": "high",
            "due_hours": 6,
            "assignee_owner_id": staff_id,
            "claimed_at": now - timedelta(hours=5),
            "events": [
                {
                    "at": _iso(now - timedelta(hours=6)),
                    "type": "create",
                    "by": boss_owner_id,
                    "by_label": boss_label,
                },
                {
                    "at": _iso(now - timedelta(hours=5)),
                    "type": "claim",
                    "by": staff_id or boss_owner_id,
                    "by_label": staff_label,
                },
                {
                    "at": _iso(now - timedelta(hours=4)),
                    "type": "in_review",
                    "by": staff_id or boss_owner_id,
                    "by_label": staff_label,
                    "note": "开始起草回复",
                },
                {
                    "at": _iso(now - timedelta(hours=2)),
                    "type": "urge",
                    "by": boss_owner_id,
                    "by_label": boss_label,
                    "note": "客户下午还要内部汇报，请尽快出初稿。",
                },
            ],
            "messages": [
                {
                    "id": f"m_{uuid4().hex[:8]}",
                    "at": _iso(now - timedelta(hours=3)),
                    "actor": "staff",
                    "actor_label": staff_label,
                    "text": "折扣按 88 折写了，交付写成 5～10 个工作日，您看是否过猛？",
                },
                {
                    "id": f"m_{uuid4().hex[:8]}",
                    "at": _iso(now - timedelta(hours=2, minutes=50)),
                    "actor": "boss",
                    "actor_label": boss_label,
                    "text": "折扣可以，交付别写死「本月上线」，改成「评估后确认」。",
                },
            ],
        },
        {
            "key": "done_visit",
            "title": "已完成：整理三月客户拜访纪要",
            "description": "拜访对象：苏州智造、杭州云帆。纪要已归档到共享盘。",
            "status": "done",
            "priority": "low",
            "due_hours": -24,
            "assignee_owner_id": staff_id,
            "claimed_at": now - timedelta(days=2),
            "finished_at": now - timedelta(hours=20),
            "events": [
                {
                    "at": _iso(now - timedelta(days=2, hours=2)),
                    "type": "create",
                    "by": boss_owner_id,
                    "by_label": boss_label,
                },
                {
                    "at": _iso(now - timedelta(days=2)),
                    "type": "claim",
                    "by": staff_id or boss_owner_id,
                    "by_label": staff_label,
                },
                {
                    "at": _iso(now - timedelta(hours=20)),
                    "type": "done",
                    "by": staff_id or boss_owner_id,
                    "by_label": staff_label,
                    "note": "纪要已发群",
                },
            ],
            "messages": [],
        },
        {
            "key": "overdue_price",
            "title": "【超时】上周报价复核仍未回传",
            "description": "原定昨天下班前完成，请今天上午务必给结论，否则我改派。",
            "status": "dispatched",
            "priority": "high",
            "due_hours": -6,
            "assignee_owner_id": staff_id,
            "events": [
                {
                    "at": _iso(now - timedelta(days=1, hours=8)),
                    "type": "create",
                    "by": boss_owner_id,
                    "by_label": boss_label,
                },
                {
                    "at": _iso(now - timedelta(hours=3)),
                    "type": "urge",
                    "by": boss_owner_id,
                    "by_label": boss_label,
                    "note": "已超时，请立即回复进展。",
                },
            ],
            "messages": [],
        },
    ]

    for sc in scenarios:
        due = now + timedelta(hours=float(sc["due_hours"]))
        row = TaskDispatch(
            id=f"td_demo_{uuid4().hex[:10]}",
            dispatcher_id=boss_owner_id,
            dispatcher_label=boss_label,
            assignee_label=staff_label,
            assignee_owner_id=sc.get("assignee_owner_id") or "",
            title=sc["title"],
            description=sc["description"],
            status=sc["status"],
            priority=sc["priority"],
            due_at=due,
            claimed_at=sc.get("claimed_at"),
            finished_at=sc.get("finished_at"),
            extra={
                "bus": "task_dispatch",
                "version": 1,
                "demo_tag": DEMO_TAG,
                "demo_key": sc["key"],
                "events": sc.get("events") or [],
                "messages": sc.get("messages") or [],
            },
        )
        db.add(row)
        created.append({"id": row.id, "key": sc["key"], "status": sc["status"], "title": sc["title"]})

    # 客户邮件（挂在上级账号，演示邮件页）
    customer_mails = [
        {
            "subject": "【询价】AI办公标准版 30 席位报价咨询",
            "sender": "采购部 李婷 <purchase@xinghe-tech.example>",
            "body": (
                "王经理您好，\n\n"
                "我司计划采购 AI 办公系统标准版约 30 个席位，想确认：\n"
                "1）标准版按席位年费及 30 席折扣；\n"
                "2）合同签署后交付开通周期；\n"
                "3）华东区域是否有足够实施与培训资源支持上线。\n\n"
                "请回复正式报价与可承诺时间。谢谢！\n\n"
                f"[{DEMO_TAG}]\n"
            ),
            "snippet": "星河科技 · 30 席询价",
            "folder": "inbox",
            "category": "defense_demo_customer",
            "status": "unread",
        },
        {
            "subject": "合同附件补齐提醒（营业执照）",
            "sender": "法务协作 <legal@partner.example>",
            "body": (
                "您好，客户侧合同附件仍缺营业执照彩扫与授权书。\n"
                "请协助催办，周五前归档。\n\n"
                f"[{DEMO_TAG}]\n"
            ),
            "snippet": "催办合同附件",
            "folder": "inbox",
            "category": "defense_demo_customer",
            "status": "unread",
        },
        {
            "subject": "【AI草稿】回复星河科技询价（待你确认）",
            "sender": "AI Office",
            "body": (
                "李婷您好：\n\n"
                "关于贵司 30 席标准版询价，初步口径如下：\n"
                "1）30 席适用约 88 折；\n"
                "2）签署后约 5～10 个工作日开通；\n"
                "3）华东实施资源需评估后确认排期，不便承诺「本月内上线」。\n\n"
                "如需调整折扣或交付表述，请告知。\n\n"
                f"[{DEMO_TAG}]\n"
            ),
            "snippet": "待审草稿 · 询价回复",
            "folder": "drafts",
            "category": "defense_demo_draft",
            "status": "read",
        },
    ]

    mail_ids: list[int] = []
    for m in customer_mails:
        email = Email(
            owner_id=boss_owner_id,
            subject=m["subject"][:500],
            sender=m["sender"],
            recipients=boss_label,
            body=m["body"],
            status=m["status"],
            folder=m["folder"],
            category=m["category"],
            snippet=m["snippet"],
            source="system",
            mailbox="",
            received_at=now - timedelta(hours=5),
        )
        db.add(email)
        await db.flush()
        mail_ids.append(int(email.id))

    # 把询价交办挂上第一封客户邮件 id（若已生成）
    if mail_ids and created:
        first = await db.get(TaskDispatch, created[0]["id"])
        if first is not None:
            first.email_id = mail_ids[0]

    await db.commit()
    return {
        "cleared": cleared,
        "dispatches": created,
        "email_ids": mail_ids,
        "boss_owner_id": boss_owner_id,
        "staff_owner_id": staff_id,
        "tips": [
            "小程序：王主管看「我交办的」；小李看「待办理/进行中」",
            "PC：打开 /dispatch，Tab 切换各状态",
            "邮件页：上级账号可见客户询价与 AI 草稿",
            "点进交办详情可看事单会话时间线",
        ],
    }
