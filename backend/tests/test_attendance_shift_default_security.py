"""按人班次安全：审计归属、组织成员校验、禁止回填、列表仅成员。"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.auth import owner_id_for_phone
from app.db.base import Base
from app.models.attendance import AttendanceAuditLog, AttendanceSettings, AttendanceShift
from app.models.org import OrgDepartment, OrgDepartmentMember
from app.services.attendance_calculator import AttendanceCalculator
from app.services.attendance_rules import SHIFT_EARLY_ID, SHIFT_STANDARD_ID
from app.services.attendance_service import AttendanceService


async def _seed(db) -> None:
    db.add(
        AttendanceSettings(
            id="00000000-0000-4000-8000-000000000010",
            name="默认",
            timezone="Asia/Shanghai",
            workdays=[1, 2, 3, 4, 5],
            enabled=True,
        )
    )
    for sid, code, name, start, end in (
        (SHIFT_STANDARD_ID, "standard", "标准班", "09:00", "18:00"),
        (SHIFT_EARLY_ID, "early", "早班", "08:00", "17:00"),
    ):
        db.add(
            AttendanceShift(
                id=sid,
                code=code,
                name=name,
                work_start=start,
                work_end=end,
                late_grace_minutes=0,
                early_leave_grace_minutes=0,
                punch_in_window_start="06:00",
                punch_in_window_end="12:00",
                punch_out_window_start="16:00",
                punch_out_window_end="23:59",
                enabled=True,
            )
        )
    dept = OrgDepartment(id=str(uuid4()), name="研发", code="rd_shift_sec")
    db.add(dept)
    phone = "13900001111"
    db.add(
        OrgDepartmentMember(
            id=str(uuid4()),
            department_id=dept.id,
            phone=phone,
            owner_id=owner_id_for_phone(phone),
            is_manager=False,
        )
    )
    await db.commit()


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        await _seed(db)
        yield db
    await engine.dispose()


@pytest.fixture
def secure_shift_settings(monkeypatch):
    def apply(*, prehire: bool = False, backdate: bool = False):
        fake = type(
            "S",
            (),
            {
                "attendance_shift_allow_prehire": prehire,
                "attendance_shift_allow_backdate": backdate,
            },
        )()
        monkeypatch.setattr("app.core.config.get_settings", lambda: fake)
        monkeypatch.setattr("app.services.attendance_service.get_settings", lambda: fake)
        return fake

    return apply


@pytest.mark.asyncio
async def test_audit_owner_is_actor_not_target(db_session, secure_shift_settings) -> None:
    secure_shift_settings(prehire=False, backdate=False)
    phone = "13900001111"
    target = owner_id_for_phone(phone)
    actor = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    svc = AttendanceService(db_session, target)
    await svc.set_default_shift(SHIFT_EARLY_ID, effective_from=date.today().isoformat(), actor_id=actor)

    rows = (
        await db_session.execute(
            select(AttendanceAuditLog).where(AttendanceAuditLog.action == "shift_default")
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].owner_id == actor
    assert rows[0].payload_snapshot.get("target_owner_id") == target
    assert rows[0].payload_snapshot.get("actor_id") == actor


@pytest.mark.asyncio
async def test_reject_non_org_member(db_session, secure_shift_settings) -> None:
    secure_shift_settings(prehire=False, backdate=False)
    ghost = owner_id_for_phone("13800009999")
    svc = AttendanceService(db_session, ghost)
    with pytest.raises(ValueError, match="target_not_org_member"):
        await svc.set_default_shift(SHIFT_EARLY_ID)
    with pytest.raises(ValueError, match="target_not_org_member"):
        await svc.clear_default_shifts(actor_id="admin")


@pytest.mark.asyncio
async def test_prehire_bypass_when_enabled(db_session, secure_shift_settings) -> None:
    secure_shift_settings(prehire=True, backdate=False)
    ghost = owner_id_for_phone("13800008888")
    svc = AttendanceService(db_session, ghost)
    data = await svc.set_default_shift(SHIFT_EARLY_ID, effective_from=date.today().isoformat(), actor_id="admin")
    assert data["shift_id"] == SHIFT_EARLY_ID


@pytest.mark.asyncio
async def test_list_org_members_only_hides_ghost(db_session, secure_shift_settings) -> None:
    secure_shift_settings(prehire=True, backdate=False)
    member = owner_id_for_phone("13900001111")
    ghost = owner_id_for_phone("13800007777")
    calc = AttendanceCalculator(db_session)
    today = date.today().isoformat()
    await calc.set_user_default_shift(owner_id=member, shift_id=SHIFT_EARLY_ID, effective_from=today)
    await calc.set_user_default_shift(owner_id=ghost, shift_id=SHIFT_EARLY_ID, effective_from=today)
    await db_session.commit()

    scoped = await calc.list_user_default_shifts(mode="current", org_members_only=True)
    assert len(scoped) == 1
    assert scoped[0]["owner_id"] == member
    assert scoped[0]["phone"] == "13900001111"

    all_rows = await calc.list_user_default_shifts(mode="current", org_members_only=False)
    assert len(all_rows) == 2


@pytest.mark.asyncio
async def test_backdate_denied_by_default(db_session, secure_shift_settings) -> None:
    secure_shift_settings(prehire=False, backdate=False)
    target = owner_id_for_phone("13900001111")
    svc = AttendanceService(db_session, target)
    past = (date.today() - timedelta(days=3)).isoformat()
    with pytest.raises(ValueError, match="effective_from_backdate_denied"):
        await svc.set_default_shift(SHIFT_EARLY_ID, effective_from=past, actor_id="admin")


def test_rate_limit_memory_fallback() -> None:
    from app.core import rate_limit

    oid = f"rl-test-{uuid4()}"
    key_route = "attendance:shift_default"
    # 清空该 key 的内存桶
    with rate_limit._lock:
        rate_limit._buckets.pop(f"{oid}:{key_route}", None)
    for _ in range(10):
        rate_limit.check_rate_limit(oid, key_route)
    with pytest.raises(Exception) as ei:
        rate_limit.check_rate_limit(oid, key_route)
    assert getattr(ei.value, "status_code", None) == 429