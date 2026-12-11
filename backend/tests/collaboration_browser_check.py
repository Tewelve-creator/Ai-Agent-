"""Two browser sessions against an isolated collaboration database, no business writes.

Run from backend: python tests/collaboration_browser_check.py
The existing frontend must be running on port 5173.
"""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI, Request
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
import uvicorn
from playwright.sync_api import sync_playwright, expect
from app.api.v1.endpoints.collaboration import router
from app.core.auth import get_owner_id, get_demo_role
from app.db.session import get_db
from app.models.collaboration import SharedSpace, SharedMember, SharedTask, SharedDocument, SharedAsset, SharedMilestone, SharedMessage


def run():
    with tempfile.TemporaryDirectory(prefix="collab-ui-") as directory:
        engine = create_async_engine("sqlite+aiosqlite:///" + (Path(directory) / "test.db").as_posix())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        @asynccontextmanager
        async def lifespan(app):
            async with engine.begin() as connection:
                for model in (SharedSpace, SharedMember, SharedTask, SharedDocument, SharedAsset, SharedMilestone, SharedMessage):
                    await connection.run_sync(model.__table__.create)
            yield
            await engine.dispose()
        app = FastAPI(lifespan=lifespan)
        app.include_router(router, prefix="/api/v1/collaboration")
        async def database():
            async with sessions() as db:
                yield db
        async def identity(request: Request):
            return request.headers["x-owner-id"]
        app.dependency_overrides[get_db] = database
        app.dependency_overrides[get_owner_id] = identity
        app.dependency_overrides[get_demo_role] = lambda: "employee"
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
        thread.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, channel="chrome")
                errors = []
                def session(name):
                    with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8000/api/v1/auth/ticket", method="POST")) as response:
                        auth = json.load(response)["data"]
                    context = browser.new_context(viewport={"width": 1500, "height": 1000})
                    storage = {
                        "aioffice-auth": json.dumps({"state": {"token": auth["ticket"], "loggedAt": int(time.time()*1000), "user": {"phone": "", "email": "", "name": name, "role": "employee", "roleLabel": "员工", "permissions": ["home:view"]}}, "version": 0}),
                        "ai-agent-owner-id": auth["owner_id"],
                        "ai-agent-owner-ticket": json.dumps({"ownerId": auth["owner_id"], "ticket": auth["ticket"], "expiresAt": auth["expires_at"]*1000}),
                        "aioffice-onboarding-v3:anonymous:employee": "done",
                    }
                    context.add_init_script("for (const [key,value] of Object.entries(" + json.dumps(storage) + ")) localStorage.setItem(key,value);")
                    page = context.new_page()
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    def forward(route):
                        path = route.request.url.split("/api/v1/collaboration", 1)[1]
                        response = route.fetch(url=f"http://127.0.0.1:{port}/api/v1/collaboration{path}")
                        route.fulfill(response=response)
                    page.route("**/api/v1/collaboration**", forward)
                    page.goto("http://127.0.0.1:5173/collaboration")
                    page.wait_for_load_state("networkidle")
                    return page
                a, b = session("组员甲"), session("组员乙")
                def button(page, label):
                    return page.locator("button:visible").filter(has_text=label).last

                a.wait_for_selector("text=多人协同办公")
                button(a, "创建空间").click()
                a.get_by_label("空间名称", exact=True).fill("双人协作验证")
                a.locator(".ant-modal:visible .ant-modal-footer .ant-btn-primary").click()
                expect(a.get_by_role("heading", name="双人协作验证")).to_be_visible()
                button(a, "邀请成员").click()
                invite_modal = a.locator(".ant-modal:visible")
                invite_modal.get_by_label("组员手机号", exact=True).fill("15345441314")
                invite_modal.get_by_placeholder("不填写时显示手机号后四位").fill("直邀成员")
                button(a, "添加成员").click()
                a.locator(".ant-modal:visible .ant-modal-footer button").click()
                expect(a.locator(".co-member").filter(has_text="直邀成员")).to_be_visible()
                button(a, "邀请成员").click()
                button(a, "生成邀请码").click()
                code = a.get_by_label("空间邀请码").input_value()
                a.locator(".ant-modal:visible .ant-modal-footer button").click()
                # 负责人误把自己的邀请码粘贴到“加入空间”时，应回到已有空间而非留在空白状态。
                button(a, "加入空间").click()
                a.locator(".ant-modal:visible").get_by_label("邀请码", exact=True).fill(code)
                a.locator(".ant-modal:visible .ant-modal-footer .ant-btn-primary").click()
                expect(a.locator(".ant-modal:visible")).to_have_count(0)
                expect(a.get_by_role("heading", name="双人协作验证")).to_be_visible()
                button(b, "加入空间").click()
                b.get_by_label("邀请码", exact=True).fill(code)
                b.locator(".ant-modal:visible .ant-modal-footer .ant-btn-primary").click()
                expect(b.get_by_role("heading", name="双人协作验证")).to_be_visible()
                # 核心协作能力：共同产出一份文档，而不是只下发任务。
                button(a, "空白文档").click()
                a.get_by_label("文档标题", exact=True).fill("发布方案共编稿")
                a.get_by_label("共同编辑内容", exact=True).fill("负责人草稿：确认发布范围")
                expect(a.get_by_text("正在自动保存…", exact=True)).to_be_visible()
                expect(a.get_by_text("已自动保存", exact=True)).to_be_visible(timeout=6000)
                b.bring_to_front()
                expect(b.locator(".co-document-list button").filter(has_text="发布方案共编稿")).to_be_visible(timeout=15000)
                b.locator(".co-document-list button").filter(has_text="发布方案共编稿").click()
                b.get_by_label("文档评论", exact=True).fill("@组员甲 我已补充风险项")
                button(b, "发表评论").click()
                a.bring_to_front()
                a.locator(".co-document-list button").filter(has_text="发布方案共编稿").click()
                expect(a.get_by_text("@组员甲 我已补充风险项", exact=True)).to_be_visible(timeout=15000)
                button(a, "返回空间").click()
                button(a, "新建任务").click()
                a.get_by_label("任务标题", exact=True).fill("一起完成发布资料")
                a.get_by_label("任务负责人", exact=True).click()
                a.locator(".ant-select-dropdown:visible .ant-select-item-option").filter(has_text="组员乙").click()
                a.locator(".ant-drawer:visible .ant-drawer-extra button").filter(has_text="创建任务").click()
                b.bring_to_front()
                expect(b.locator(".co-task").filter(has_text="一起完成发布资料")).to_be_visible(timeout=15000)
                b.locator(".co-task").filter(has_text="一起完成发布资料").click()
                button(b, "开始任务").click()
                a.bring_to_front()
                expect(a.locator(".co-doing .co-task")).to_contain_text("一起完成发布资料", timeout=15000)
                b.bring_to_front()
                b.locator(".co-doing .co-task").filter(has_text="一起完成发布资料").click()
                b.get_by_label("交付说明", exact=True).fill("发布资料已整理并提交")
                button(b, "提交验收").click()
                a.bring_to_front()
                expect(a.locator(".co-review .co-task")).to_contain_text("一起完成发布资料", timeout=15000)
                a.locator(".co-review .co-task").filter(has_text="一起完成发布资料").click()
                a.get_by_label("验收意见", exact=True).fill("内容完整，可以发布")
                button(a, "验收通过").click()
                expect(a.locator(".co-done .co-task")).to_contain_text("一起完成发布资料", timeout=15000)
                b.get_by_label("空间讨论内容").fill("资料已开始整理")
                button(b, "发送消息").click()
                a.bring_to_front()
                expect(a.get_by_text("资料已开始整理", exact=True)).to_be_visible(timeout=15000)
                a.screenshot(path=str(Path(tempfile.gettempdir()) / "aioffice-collaboration-check.png"), full_page=True)
                a.set_viewport_size({"width": 390, "height": 844})
                assert a.locator(".co-page").evaluate("el => el.scrollWidth <= el.clientWidth"), "Collaboration page overflows on mobile"
                a.set_viewport_size({"width": 1500, "height": 1000})
                button(a, "删除空间").click()
                a.locator(".ant-popconfirm:visible .ant-btn-primary").click()
                expect(a.get_by_role("heading", name="让团队在这里一起工作")).to_be_visible()
                assert not errors, errors
                browser.close()
                print("PASS: two users coedit a document, comment, complete a task lifecycle, and mobile fits")
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            sock.close()


if __name__ == "__main__":
    run()
