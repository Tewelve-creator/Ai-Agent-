"""Exercise separate users against HTTP routes with an isolated database."""
import pytest
import pytest_asyncio
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.api.v1.endpoints.collaboration import router
from app.core.auth import get_owner_id, get_demo_role, owner_id_for_phone
from app.db.session import get_db
from app.models.collaboration import SharedSpace, SharedMember, SharedTask, SharedDocument, SharedSpreadsheet, SharedDocumentVersion, SharedSpreadsheetVersion, SharedAsset, SharedMilestone, SharedMessage, SharedLink


@pytest_asyncio.fixture
async def client():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        for model in (SharedSpace, SharedMember, SharedTask, SharedDocument, SharedSpreadsheet, SharedDocumentVersion, SharedSpreadsheetVersion, SharedAsset, SharedMilestone, SharedMessage, SharedLink):
            await connection.run_sync(model.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async def database():
        async with factory() as session:
            yield session
    async def identity(request: Request):
        return request.headers.get("x-test-user", "alice")
    app = FastAPI()
    app.include_router(router, prefix="/collaboration")
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_owner_id] = identity
    app.dependency_overrides[get_demo_role] = lambda: "employee"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http
    await engine.dispose()


async def setup_team(client):
    result = await client.post("/collaboration", json={"name": "协作测试", "display_name": "Alice"})
    assert result.status_code == 200, result.text
    sid = result.json()["id"]
    code = (await client.post(f"/collaboration/{sid}/invite")).json()["code"]
    result = await client.post("/collaboration/join", headers={"x-test-user": "bob"}, json={"code": code, "display_name": "Bob"})
    assert result.status_code == 200
    return sid, code


@pytest.mark.asyncio
async def test_two_members_see_tasks_comments_and_conflict(client):
    sid, _ = await setup_team(client)
    body = {"title": "共同整理资料", "description": "汇总本周材料", "assignee_id": "bob"}
    created = await client.post(f"/collaboration/{sid}/tasks", json=body)
    assert created.status_code == 200
    bob = {"x-test-user": "bob"}
    view = (await client.get(f"/collaboration/{sid}", headers=bob)).json()
    task = view["tasks"][0]
    assert task["assignee_id"] == "bob"
    assert (await client.post(f"/collaboration/{sid}/tasks/{task['id']}/start", headers=bob)).status_code == 200
    # An old editor must not silently overwrite the other user's change.
    assert (await client.patch(f"/collaboration/{sid}/tasks/{task['id']}",
        json={**task, "title": "过期编辑", "status": "doing"})).status_code == 409
    assert (await client.post(f"/collaboration/{sid}/messages", headers=bob,
        json={"content": "我已经开始了", "task_id": task["id"]})).status_code == 200
    latest = (await client.get(f"/collaboration/{sid}")).json()
    assert latest["tasks"][0]["status"] == "doing"
    assert any(m["content"] == "我已经开始了" and m["author"] == "Bob" for m in latest["messages"])


@pytest.mark.asyncio
async def test_members_can_coedit_document_comment_and_conflict_is_protected(client):
    sid, _ = await setup_team(client)
    created = await client.post(f"/collaboration/{sid}/documents", json={"title": "发布会议纪要", "content": "第一版结论"})
    assert created.status_code == 200
    document_id = created.json()["id"]
    bob = {"x-test-user": "bob"}
    view = (await client.get(f"/collaboration/{sid}", headers=bob)).json()
    document = view["documents"][0]
    assert document["id"] == document_id
    saved = await client.patch(f"/collaboration/{sid}/documents/{document_id}", headers=bob,
        json={**document, "content": "第一版结论\nBob 补充：确认上线窗口"})
    assert saved.status_code == 200
    versions = await client.get(f"/collaboration/{sid}/documents/{document_id}/versions", headers=bob)
    assert versions.status_code == 200
    assert {item["version"] for item in versions.json()} >= {1, 2}
    restored = await client.post(f"/collaboration/{sid}/documents/{document_id}/versions/restore", headers=bob, json={"version": 1})
    assert restored.status_code == 200
    assert restored.json()["version"] == 3
    # The owner still holding the old version must be asked to merge instead of overwriting Bob's content.
    conflict = await client.patch(f"/collaboration/{sid}/documents/{document_id}", json={**document, "content": "负责人旧草稿"})
    assert conflict.status_code == 409
    commented = await client.post(f"/collaboration/{sid}/messages", headers=bob,
        json={"content": "@Alice 请确认上线时间", "document_id": document_id})
    assert commented.status_code == 200
    latest = (await client.get(f"/collaboration/{sid}")).json()
    assert latest["documents"][0]["content"] == "第一版结论"
    assert any(m["kind"] == "document_comment" and m["document_id"] == document_id for m in latest["messages"])


@pytest.mark.asyncio
async def test_members_manage_project_milestones_with_member_scope(client):
    sid, _ = await setup_team(client)
    created = await client.post(f"/collaboration/{sid}/milestones", json={"title": "完成客户演示", "due_date": "2026-10-01"})
    assert created.status_code == 200
    milestone = created.json()
    assert (await client.patch(f"/collaboration/{sid}/milestones/{milestone['id']}", headers={"x-test-user": "bob"}, json={"status": "doing"})).status_code == 200
    detail = (await client.get(f"/collaboration/{sid}")).json()
    assert detail["milestones"][0]["status"] == "doing"
    assert (await client.patch(f"/collaboration/{sid}/milestones/{milestone['id']}", headers={"x-test-user": "outsider"}, json={"status": "done"})).status_code == 404


@pytest.mark.asyncio
async def test_assignee_submits_and_owner_can_approve_or_return(client):
    sid, _ = await setup_team(client)
    created = await client.post(f"/collaboration/{sid}/tasks", json={"title": "交付版本", "assignee_id": "bob"})
    tid = created.json()["id"]
    bob = {"x-test-user": "bob"}
    assert (await client.post(f"/collaboration/{sid}/tasks/{tid}/start", headers=bob)).status_code == 200
    assert (await client.post(f"/collaboration/{sid}/tasks/{tid}/submit", headers=bob, json={"summary": "版本已部署到测试环境"})).status_code == 200
    assert (await client.post(f"/collaboration/{sid}/tasks/{tid}/review", headers=bob, json={"approved": True})).status_code == 403
    assert (await client.post(f"/collaboration/{sid}/tasks/{tid}/review", json={"approved": False, "comment": "请补充验收截图"})).status_code == 200
    assert (await client.post(f"/collaboration/{sid}/tasks/{tid}/submit", headers=bob, json={"summary": "已补充验收截图"})).status_code == 200
    assert (await client.post(f"/collaboration/{sid}/tasks/{tid}/review", json={"approved": True, "comment": "验收通过"})).status_code == 200
    detail = (await client.get(f"/collaboration/{sid}")).json()
    assert detail["tasks"][0]["status"] == "done"
    assert any("提交验收：版本已部署到测试环境" in m["content"] for m in detail["messages"])
    assert any("验收通过：验收通过" in m["content"] for m in detail["messages"])


@pytest.mark.asyncio
async def test_membership_and_readonly_enforced(client):
    sid, code = await setup_team(client)
    stranger = {"x-test-user": "outsider"}
    assert (await client.get("/collaboration", headers=stranger)).json() == []
    assert (await client.get(f"/collaboration/{sid}", headers=stranger)).status_code == 404
    bob = {"x-test-user": "bob"}
    assert (await client.post(f"/collaboration/{sid}/invite", headers=bob)).status_code == 403
    assert (await client.patch(f"/collaboration/{sid}/members/bob", json={"role": "viewer"})).status_code == 200
    assert (await client.post(f"/collaboration/{sid}/tasks", headers=bob, json={"title": "越权"})).status_code == 403
    assert (await client.post(f"/collaboration/{sid}/messages", headers=bob, json={"content": "越权"})).status_code == 403
    assert (await client.delete(f"/collaboration/{sid}/members/bob")).status_code == 200
    assert (await client.get(f"/collaboration/{sid}", headers=bob)).status_code == 404
    assert (await client.post("/collaboration/join", headers=bob, json={"code": code, "display_name": "Bob"})).status_code == 400
    assert (await client.delete(f"/collaboration/{sid}/members/alice")).status_code == 400


@pytest.mark.asyncio
async def test_wrong_assignee_cross_space_task_and_invite_rotation(client):
    sid, code = await setup_team(client)
    assert (await client.post(f"/collaboration/{sid}/tasks", json={"title": "错误指派", "assignee_id": "outsider"})).status_code == 400
    assert (await client.post(f"/collaboration/{sid}/messages", json={"content": "跨空间", "task_id": "not-here"})).status_code == 404
    assert (await client.post(f"/collaboration/{sid}/tasks", json={"title": "  "})).status_code == 422
    await client.post(f"/collaboration/{sid}/invite")
    assert (await client.post("/collaboration/join", headers={"x-test-user": "carol"}, json={"code": code, "display_name": "Carol"})).status_code == 400


@pytest.mark.asyncio
async def test_owner_can_invite_member_by_login_phone_and_see_them_immediately(client):
    created = await client.post("/collaboration", json={"name": "直邀测试", "display_name": "Alice"})
    sid = created.json()["id"]
    response = await client.post(f"/collaboration/{sid}/members", json={
        "phone": "15345441314", "display_name": "李同事", "role": "editor"
    })
    assert response.status_code == 200, response.text
    target = owner_id_for_phone("15345441314")
    detail = (await client.get(f"/collaboration/{sid}")).json()
    assert any(m["owner_id"] == target and m["name"] == "李同事" for m in detail["members"])
    assert sid in [s["id"] for s in (await client.get("/collaboration", headers={"x-test-user": target})).json()]
    code = (await client.post(f"/collaboration/{sid}/invite")).json()["code"]
    assert (await client.post("/collaboration/join", json={"code": code, "display_name": "Alice again"})).status_code == 400
    assert (await client.post(f"/collaboration/{sid}/members", headers={"x-test-user": "outsider"}, json={"phone": "15345441315"})).status_code == 404


@pytest.mark.asyncio
async def test_only_owner_can_delete_space_and_all_contents_disappear(client):
    sid, _ = await setup_team(client)
    await client.post(f"/collaboration/{sid}/tasks", json={"title": "待删除任务"})
    await client.post(f"/collaboration/{sid}/messages", json={"content": "待删除讨论"})
    assert (await client.delete(f"/collaboration/{sid}", headers={"x-test-user": "bob"})).status_code == 403
    deleted = await client.delete(f"/collaboration/{sid}")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted"] == {"tasks": 1, "documents": 0, "spreadsheets": 0, "assets": 0, "milestones": 0, "messages": 5, "members": 2}
    assert (await client.get(f"/collaboration/{sid}")).status_code == 404
    assert (await client.get(f"/collaboration/{sid}", headers={"x-test-user": "bob"})).status_code == 404
