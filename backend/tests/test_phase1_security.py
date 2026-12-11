from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.owner_ticket import verify_owner_ticket
from app.db.base import Base
from app.schemas.calendar import CalendarEventCreate
from app.schemas.email import EmailCreate
from app.schemas.oa import OAFlowCreate
from app.services.auth_service import _CODES, _CodeEntry, verify_login_code
from app.services.calendar_service import CalendarService
from app.services.email_service import EmailService
from app.services.file_registry import register_file, require_file_owner
from app.services.oa_service import OAService


def test_login_returns_backend_verified_identity() -> None:
    email = "phase1@example.com"
    _CODES[email] = _CodeEntry("123456", time.time() + 60, time.time())
    result = verify_login_code(email, "123456")

    assert result.token == result.ticket
    assert verify_owner_ticket(result.owner_id, result.ticket)


def test_login_code_is_locked_after_five_failures() -> None:
    email = "lockout@example.com"
    _CODES[email] = _CodeEntry("123456", time.time() + 60, time.time())
    for _ in range(4):
        with pytest.raises(ValueError, match="验证码错误"):
            verify_login_code(email, "000000")
    with pytest.raises(ValueError, match="错误次数过多"):
        verify_login_code(email, "000000")
    assert email not in _CODES


@pytest.mark.asyncio
async def test_business_resources_are_isolated_by_owner() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    owner_a = "11111111-1111-4111-8111-111111111111"
    owner_b = "22222222-2222-4222-8222-222222222222"
    now = datetime.now(timezone.utc)

    async with session_factory() as db:
        email = await EmailService(db, owner_a).create_email(
            EmailCreate(subject="A", sender="a@example.com", source="upload")
        )
        assert await EmailService(db, owner_b).get_email(email.id) is None

        event = await CalendarService(db, owner_a).create_event(
            CalendarEventCreate(
                title="A",
                start_at=now,
                end_at=now + timedelta(hours=1),
            )
        )
        assert await CalendarService(db, owner_b).get_event(event.id) is None

        flow = await OAService(db, owner_a).create_flow(OAFlowCreate(title="A"))
        assert await OAService(db, owner_b).get_flow(flow.id) is None

        await register_file(
            db,
            file_id="file-a",
            owner_id=owner_a,
            filename="a.xlsx",
            size=1,
            object_key="excel/file-a.xlsx",
            content=b"x",
        )
        with pytest.raises(PermissionError):
            await require_file_owner(db, "file-a", owner_b)

    await engine.dispose()
