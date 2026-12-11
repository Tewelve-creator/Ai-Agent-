"""会议邀请广播（不绑交办）：上级下发会议号 → 多名下属平台内收到。"""

from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from typing import Any
from uuid import uuid4

from app.core.auth import DEMO_STAFF_KEYS, owner_id_for_demo_account
from app.core.timefmt import to_iso_utc

_BUS: list[dict[str, Any]] = []
_LOCK = Lock()
_BUS_MAX = 80


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def demo_staff_owner_ids() -> list[str]:
    """演示下属名单（与派发台可选对象一致）。"""
    return [owner_id_for_demo_account(k) for k in DEMO_STAFF_KEYS]


def broadcast_meeting_invite(
    *,
    from_owner_id: str,
    from_label: str = "",
    title: str = "",
    meeting_code: str = "",
    join_url: str = "",
    room_name: str = "",
    text: str = "",
    target_owner_ids: list[str] | None = None,
    scope: str = "all_demo_staff",
) -> dict[str, Any]:
    """上级广播一条会议邀请；每位下属各收一份。"""
    code = (meeting_code or "").strip() or f"{uuid4().int % 10**9:09d}"
    join = (join_url or "").strip() or f"/calendar?tab=video&code={code}"
    meet_title = (title or "").strip() or "内部即时会议"
    body = (text or "").strip() or f"请参加「{meet_title}」，会议号 {code}"
    from_id = (from_owner_id or "").strip()
    label = (from_label or "上级").strip()[:40] or "上级"

    targets: list[str] = []
    if target_owner_ids:
        targets.extend(str(x).strip() for x in target_owner_ids if str(x).strip())
    if (scope or "").strip().lower() in {"all_demo_staff", "all_staff", "demo"}:
        targets.extend(demo_staff_owner_ids())

    # 去重，且不发给自己
    uniq: list[str] = []
    seen: set[str] = set()
    for tid in targets:
        if tid == from_id or tid in seen:
            continue
        seen.add(tid)
        uniq.append(tid)

    if not uniq:
        # 兜底：至少发给演示小李
        uniq = [x for x in demo_staff_owner_ids() if x != from_id]

    batch_id = f"mb_{uuid4().hex[:10]}"
    at = to_iso_utc(_utcnow()) or ""
    created: list[dict[str, Any]] = []

    with _LOCK:
        for tid in uniq:
            item = {
                "id": f"mi_{uuid4().hex[:10]}",
                "batch_id": batch_id,
                "target_owner_id": tid,
                "from_owner_id": from_id,
                "from_label": label,
                "title": meet_title,
                "text": body,
                "meeting_code": code,
                "join_url": join,
                "room_name": (room_name or f"instant_{code}").strip()[:120],
                "at": at,
                "unread": True,
                "kind": "meeting_invite",
            }
            _BUS.insert(0, item)
            created.append(dict(item))
        del _BUS[_BUS_MAX:]

    return {
        "batch_id": batch_id,
        "meeting_code": code,
        "join_url": join,
        "title": meet_title,
        "target_count": len(created),
        "targets": uniq,
        "items": created,
    }


def list_meeting_invites(owner_id: str, *, unread_only: bool = True) -> list[dict[str, Any]]:
    oid = (owner_id or "").strip()
    with _LOCK:
        items = [dict(x) for x in _BUS if x.get("target_owner_id") == oid]
    if unread_only:
        items = [x for x in items if x.get("unread")]
    return items


def ack_meeting_invite(owner_id: str, invite_id: str) -> bool:
    oid = (owner_id or "").strip()
    iid = (invite_id or "").strip()
    with _LOCK:
        for item in _BUS:
            if item.get("id") == iid and item.get("target_owner_id") == oid:
                item["unread"] = False
                return True
    return False
