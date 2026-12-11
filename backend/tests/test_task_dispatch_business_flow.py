import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.email import Email
from app.models.workflow import TaskDispatch
from app.services import task_dispatch_service as service


@pytest.mark.asyncio
async def test_dispatch_requires_assignee_work_and_dispatcher_approval():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Email.__table__.create)
        await conn.run_sync(TaskDispatch.__table__.create)

    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        row = await service.create_dispatch(
            db,
            dispatcher_id="boss-1",
            dispatcher_label="主管",
            assignee_owner_id="staff-1",
            assignee_label="专员",
            title="核对报价",
        )
        notice = await db.get(Email, row.notify_email_id)
        assert notice is not None
        assert notice.owner_id == "staff-1"
        assert notice.status == "unread"

        status, row = await service.claim_dispatch(
            db, dispatch_id=row.id, owner_id="staff-1", actor_label="专员"
        )
        assert status == "claimed" and row.status == "claimed"
        assert notice.status == "read"

        status, _ = await service.transition_dispatch(
            db, dispatch_id=row.id, owner_id="boss-1", to_status="in_progress"
        )
        assert status == "forbidden"

        for expected_from, expected_to in [
            ("claimed", "in_progress"),
            ("in_progress", "in_review"),
        ]:
            assert row.status == expected_from
            status, row = await service.transition_dispatch(
                db, dispatch_id=row.id, owner_id="staff-1", to_status=expected_to
            )
            assert status == "ok" and row.status == expected_to

        status, _ = await service.transition_dispatch(
            db, dispatch_id=row.id, owner_id="staff-1", to_status="done"
        )
        assert status == "forbidden"

        status, row = await service.transition_dispatch(
            db,
            dispatch_id=row.id,
            owner_id="boss-1",
            to_status="returned",
            note="请补充附件",
        )
        assert status == "ok" and row.status == "returned"

        status, row = await service.transition_dispatch(
            db, dispatch_id=row.id, owner_id="staff-1", to_status="in_progress"
        )
        assert status == "ok" and row.status == "in_progress"
        status, row = await service.transition_dispatch(
            db, dispatch_id=row.id, owner_id="staff-1", to_status="in_review"
        )
        assert status == "ok" and row.status == "in_review"
        status, row = await service.transition_dispatch(
            db, dispatch_id=row.id, owner_id="boss-1", to_status="done"
        )
        assert status == "ok" and row.status == "done"
        assert row.finished_at is not None

    await engine.dispose()


@pytest.mark.asyncio
async def test_reassign_archives_old_notice_and_notifies_new_assignee():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Email.__table__.create)
        await conn.run_sync(TaskDispatch.__table__.create)

    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        row = await service.create_dispatch(
            db,
            dispatcher_id="boss-1",
            dispatcher_label="主管",
            assignee_owner_id="staff-1",
            assignee_label="专员甲",
            title="准备周报",
        )
        old_notice_id = row.notify_email_id
        status, row = await service.reassign_dispatch(
            db,
            dispatch_id=row.id,
            owner_id="boss-1",
            new_assignee_label="专员乙",
            new_assignee_owner_id="staff-2",
            extend_hours=4,
        )
        assert status == "ok"
        assert row.assignee_owner_id == "staff-2"
        assert row.notify_email_id != old_notice_id
        old_notice = await db.get(Email, old_notice_id)
        new_notice = await db.get(Email, row.notify_email_id)
        assert old_notice is not None and old_notice.status == "archived"
        assert new_notice is not None and new_notice.owner_id == "staff-2"
        assert new_notice.status == "unread"

    await engine.dispose()


@pytest.mark.asyncio
async def test_legacy_in_review_is_migrated_to_in_progress():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(TaskDispatch.__table__.create)

    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        row = TaskDispatch(
            id="td_legacy",
            dispatcher_id="boss-1",
            assignee_owner_id="staff-1",
            assignee_label="专员",
            title="旧版办理任务",
            status="in_review",
            extra={"version": 1, "events": []},
        )
        db.add(row)
        await db.commit()
        rows = await service.list_dispatches(db, owner_id="staff-1", box="active")
        assert len(rows) == 1
        assert rows[0].status == "in_progress"
        assert rows[0].extra["version"] == 2

    await engine.dispose()
