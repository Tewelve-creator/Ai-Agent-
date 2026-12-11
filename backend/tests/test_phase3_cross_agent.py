"""梁孟帅第三阶段（跨成员 Agent 联通）单元测试。

覆盖：
1. 意图识别（intent.py）：新增 RAG/EXCEL/AGENT_ROUTER 规则 + 历史缺陷回归
2. 跨成员联通工具（cross_agent_tools.py）：RagTool / ExcelTool / AgentRouterTool
   成功与降级分支（mock HTTP/MinIO/LLM，不依赖外部服务）
3. llm_service.chat_once 字符串参数兼容（防御修复）
4. assistant_agent 文件类 Tool 的 file_ids 注入

运行：.venv\\Scripts\\python.exe tests\\test_phase3_cross_agent.py（cwd = backend/）
"""

import asyncio
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.stdout.reconfigure(encoding="utf-8", write_through=True)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.agents.assistant_agent import AssistantAgent
from app.agents.cross_agent_tools import AgentRouterTool, ExcelTool, RagTool
from app.agents.intent import IntentRecognizer, IntentResult, IntentType

PASSED = 0
FAILED = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"  PASS {name}")
    else:
        FAILED += 1
        print(f"  FAIL {name} {detail}")


async def recognize(msg: str, llm_json: str | None = None) -> IntentResult:
    """规则路径优先；未命中规则时走 mock 的 LLM 识别路径。"""

    async def fake_chat_json(prompt, system=""):
        if llm_json is None:
            raise RuntimeError("mock: LLM 不应被调用")
        return llm_json

    with patch("app.agents.intent.llm_service.chat_json", side_effect=fake_chat_json):
        return await IntentRecognizer().recognize(msg)


async def run_tool(tool, params) -> str:
    chunks: list[str] = []
    async for piece in tool.run(params):
        chunks.append(piece)
    return "".join(chunks)


# ---------- 1. 意图识别 ----------
async def test_intent() -> None:
    print("[1] 意图识别 intent.py")

    # PPT 意图（含历史缺陷回归：年度总结的 PPT 不被 SUMMARY 截胡）
    r = await recognize("帮我生成一个关于 AI 办公助手年度总结的 PPT，5 页")
    check("PPT: 年度总结的PPT→ppt_tool", r.tool_name == "ppt_tool" and r.source == "rule", r.tool_name)
    check("PPT: 页数解析=5", r.params.get("pages") == 5, str(r.params.get("pages")))
    r = await recognize("做一份市场分析报告 PPT")
    check("PPT: 做一份...PPT→ppt_tool, 默认8页", r.tool_name == "ppt_tool" and r.params.get("pages") == 8, str(r.params))
    r = await recognize("帮我生成 40 页的 PPT")
    check("PPT: 页数钳制30", r.params.get("pages") == 30, str(r.params.get("pages")))

    # EXCEL 意图（优先于 DOCUMENT，避免"分析Excel"误判为文件理解）
    r = await recognize("分析这个 Excel")
    check("EXCEL: 分析Excel→excel_tool", r.tool_name == "excel_tool", r.tool_name)
    r = await recognize("帮我统计一下表格数据")
    check("EXCEL: 统计表格→excel_tool", r.tool_name == "excel_tool", r.tool_name)

    # DOCUMENT 意图不受影响
    r = await recognize("分析这个文档讲了什么")
    check("DOCUMENT: 分析文档→document_tool", r.tool_name == "document_tool", r.tool_name)

    # RAG 意图
    r = await recognize("查一下公司考勤制度")
    check("RAG: 查制度→rag_tool", r.tool_name == "rag_tool" and "制度" in r.params.get("question", ""), r.tool_name)
    r = await recognize("知识库里有什么内容")
    check("RAG: 知识库→rag_tool", r.tool_name == "rag_tool", r.tool_name)

    # AGENT_ROUTER 意图
    r = await recognize("帮我做任务拆解并多Agent协同")
    check("AGENT_ROUTER: 任务拆解→agent_router_tool", r.tool_name == "agent_router_tool", r.tool_name)

    # SUMMARY：动词化规则命中，名词"年度总结"不误触发
    r = await recognize("总结一下这段话")
    check("SUMMARY: 总结一下→summary_tool", r.tool_name == "summary_tool", r.tool_name)
    r = await recognize("帮我写年度总结", '{"intent":"chat_tool","params":{}}')
    check("SUMMARY 回归: 名词年度总结不命中规则(走LLM)", r.tool_name == "chat_tool" and r.source == "llm", r.tool_name)

    # TRANSLATE
    r = await recognize("翻译一下这句话")
    check("TRANSLATE: 翻译→translate_tool", r.tool_name == "translate_tool", r.tool_name)

    # LLM 语义识别路径
    r = await recognize("写一篇周报", '{"intent":"chat_tool","params":{}}')
    check("LLM: 普通写作→chat_tool(source=llm)", r.tool_name == "chat_tool" and r.source == "llm", f"{r.tool_name}/{r.source}")
    r = await recognize("帮我把刚才那段话梳理成要点", '{"intent":"summary_tool","params":{"text":"刚才那段话"}}')
    check("LLM: 语义识别→summary_tool", r.tool_name == "summary_tool" and r.source == "llm", r.tool_name)
    r = await recognize("非法意图兜底", '{"intent":"bad_tool","params":{}}')
    check("LLM: 非法意图→chat_tool", r.tool_name == "chat_tool", r.tool_name)
    r = await recognize("LLM异常兜底", None)
    check("LLM: 异常→fallback chat_tool", r.tool_name == "chat_tool" and r.source == "fallback", r.tool_name)


# ---------- 2. 跨成员联通工具 ----------
class FakeResp:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self._status = status

    def raise_for_status(self) -> None:
        if self._status >= 400:
            raise RuntimeError(f"HTTP {self._status}")

    def json(self) -> dict:
        return self._payload


class FakeHttpClient:
    """可注入响应的 httpx.AsyncClient 替身（patch 替换为类，handler 走类属性）。"""

    handler = None

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> bool:
        return False

    async def post(self, url: str, **kwargs):
        return FakeHttpClient.handler(url, kwargs)


class FakeDB:
    def __init__(self, files: list) -> None:
        self._files = files

    async def execute(self, query) -> "FakeDB":
        return self

    def scalars(self) -> "FakeDB":
        return self

    def all(self) -> list:
        return self._files


def fake_file(fid: str = "f1", name: str = "sales.xlsx", key: str = "uploads/u1/sales.xlsx") -> SimpleNamespace:
    return SimpleNamespace(id=fid, filename=name, object_key=key, owner_id="o1", summary=None)


async def test_cross_agent_tools() -> None:
    print("[2] 跨成员联通工具 cross_agent_tools.py")

    # RagTool 成功：带引用回答
    payload = {
        "code": 0,
        "data": {
            "answer": "根据《考勤制度》，迟到 30 分钟以内记 1 次警告。",
            "citations": [{"source": "考勤制度.pdf", "page": 3}],
            "knowledge_base_id": None,
        },
    }
    tool = RagTool()
    FakeHttpClient.handler = lambda u, k: FakeResp(payload)
    with patch("app.agents.cross_agent_tools.httpx.AsyncClient", FakeHttpClient):
        text = await run_tool(tool, {"question": "考勤制度是什么"})
    check("RAG: 成功输出答案", "考勤制度" in text, text[:40])
    check("RAG: 引用格式化", "考勤制度.pdf" in text and "第" in text or "（" in text, text[:60])
    check("RAG: ToolResult.data", tool.result is not None and tool.result.data["answer"] == payload["data"]["answer"])
    check("RAG: ToolResult.artifacts=citations", tool.result.artifacts == payload["data"]["citations"])
    check("RAG: next_action=cite", tool.result.next_action == "cite")

    # RagTool 失败降级
    tool = RagTool()

    def fail_handler(url, kwargs):
        raise RuntimeError("connection refused")

    FakeHttpClient.handler = fail_handler
    with patch("app.agents.cross_agent_tools.httpx.AsyncClient", FakeHttpClient):
        text = await run_tool(tool, {"question": "制度"})
    check("RAG: 失败降级提示", "暂不可用" in text, text[:40])
    check("RAG: 失败 next_action=retry", tool.result is not None and tool.result.next_action == "retry")

    # ExcelTool 成功：MinIO 取文件 → excel/inspect → LLM 洞察
    inspect_payload = {
        "code": 0,
        "data": {
            "sheet_names": ["销售数据"],
            "active_sheet": "销售数据",
            "rows": 4,
            "columns": 4,
            "column_names": ["月份", "销售额", "利润", "客户数"],
            "missing": {"月份": 0, "销售额": 0},
        },
    }
    tool = ExcelTool()
    ctx = SimpleNamespace(db=FakeDB([fake_file()]), owner_id="o1", conversation_id="c1", history=[])
    captured_url, captured_files = [], {}

    def excel_handler(url, kwargs):
        captured_url.append(url)
        captured_files.update(kwargs.get("files") or {})
        return FakeResp(inspect_payload)

    async def fake_chat_once(history, system=""):
        return "洞察：销售额整体呈上升趋势，4 月达到峰值。"

    FakeHttpClient.handler = excel_handler
    with patch("app.agents.cross_agent_tools.httpx.AsyncClient", FakeHttpClient), \
         patch("app.agents.cross_agent_tools.minio_service.download_bytes", return_value=b"xlsx-bytes"), \
         patch("app.agents.cross_agent_tools.llm_service.chat_once", side_effect=fake_chat_once):
        text = await run_tool(tool, {"_ctx": ctx, "file_ids": ["f1"]})
    check("EXCEL: 调用 excel/inspect 接口", any("excel/inspect" in u for u in captured_url), str(captured_url))
    check("EXCEL: 文件以 multipart 传递", "sales.xlsx" in str(captured_files.get("file") or ()))
    check("EXCEL: 输出含文件名+洞察", "sales.xlsx" in text and "洞察" in text, text[:50])
    check("EXCEL: ToolResult.data 含 inspect", tool.result.data["inspect"]["sheet_names"] == ["销售数据"])
    check("EXCEL: next_action=ppt(可接PPT生成)", tool.result.next_action == "ppt")

    # ExcelTool 文件缺失
    tool = ExcelTool()
    ctx = SimpleNamespace(db=FakeDB([]), owner_id="o1", conversation_id="c1", history=[])
    text = await run_tool(tool, {"_ctx": ctx, "file_ids": ["nope"]})
    check("EXCEL: 无文件提示", "未找到" in text, text[:40])

    # ExcelTool 接口失败降级
    tool = ExcelTool()
    ctx = SimpleNamespace(db=FakeDB([fake_file()]), owner_id="o1", conversation_id="c1", history=[])

    def fail_excel(url, kwargs):
        raise RuntimeError("inspect down")

    FakeHttpClient.handler = fail_excel
    with patch("app.agents.cross_agent_tools.httpx.AsyncClient", FakeHttpClient), \
         patch("app.agents.cross_agent_tools.minio_service.download_bytes", return_value=b"x"):
        text = await run_tool(tool, {"_ctx": ctx, "file_ids": ["f1"]})
    check("EXCEL: 失败降级提示", "分析失败" in text and "Excel 模块调用失败" in text, text[:50])

    # AgentRouterTool 成功
    payload = {"code": 0, "data": {"plan": ["识别任务", "选择 Agent", "汇总结果"], "result": "执行完成"}}
    tool = AgentRouterTool()
    FakeHttpClient.handler = lambda u, k: FakeResp(payload)
    with patch("app.agents.cross_agent_tools.httpx.AsyncClient", FakeHttpClient):
        text = await run_tool(tool, {"task": "分析销售数据并生成PPT"})
    check("AGENT: 成功输出规划", "识别任务" in text and "执行完成" in text, text[:60])
    check("AGENT: ToolResult.data", tool.result.data["plan"] == payload["data"]["plan"])

    # AgentRouterTool 失败降级
    tool = AgentRouterTool()
    FakeHttpClient.handler = lambda u, k: FakeResp({}, 500)
    with patch("app.agents.cross_agent_tools.httpx.AsyncClient", FakeHttpClient):
        text = await run_tool(tool, {"task": "x"})
    check("AGENT: 失败降级提示", "暂不可用" in text and "编排模块调用失败" in text, text[:50])


# ---------- 3. llm_service.chat_once 字符串兼容 ----------
async def test_chat_once_str() -> None:
    print("[3] llm_service.chat_once 参数兼容")

    from app.services import llm_service

    model = MagicMock()

    async def fake_ainvoke(messages):
        from langchain_core.messages import AIMessage

        return AIMessage(content="ok")

    model.ainvoke = fake_ainvoke
    with patch.object(llm_service, "get_chat_model", return_value=model):
        out = await llm_service.chat_once("直接传字符串（历史会因 .get 崩溃）", system="sys")
    check("chat_once(str) 不崩溃且返回文本", out == "ok", str(out))

    with patch.object(llm_service, "get_chat_model", return_value=model):
        out2 = await llm_service.chat_once([{"role": "user", "content": "列表形式"}], system="sys")
    check("chat_once(list) 兼容", out2 == "ok", str(out2))


# ---------- 4. assistant_agent 文件类 Tool file_ids 注入 ----------
async def test_file_ids_injection() -> None:
    print("[4] assistant_agent 文件类 Tool file_ids 注入")

    class FakeMemory:
        _current_user_msg = None

        async def add_user(self, content, file_ids=None):
            return SimpleNamespace(id="m1")

        async def prepare(self, content):
            return []

    class FakeTool:
        name = "excel_tool"

        async def run(self, params):
            self.captured = params.get("file_ids")
            yield "done"

    class FakeExecutor:
        last_record = SimpleNamespace(result=None)

        def __init__(self):
            self.captured_params = None

        async def execute_stream(self, tool, params, context):
            self.captured_params = params
            yield "done"

    fake_tool = FakeTool()
    executor = FakeExecutor()

    async def fake_recognize(message):
        return IntentResult(intent=IntentType.EXCEL, params={}, source="rule")

    fake_registry = MagicMock()
    fake_registry.get.return_value = fake_tool

    agent = AssistantAgent(db=SimpleNamespace(), conversation_id="c1")
    agent.memory = FakeMemory()
    agent.executor = executor

    with patch("app.agents.assistant_agent.IntentRecognizer", return_value=SimpleNamespace(recognize=fake_recognize)), \
         patch("app.agents.assistant_agent.get_registry", return_value=fake_registry):
        chunks = []
        async for piece in agent.run_stream({"message": "分析 Excel", "file_ids": ["f1", "f2"], "owner_id": "o1"}):
            chunks.append(piece)

    check("excel_tool 注入 file_ids", executor.captured_params.get("file_ids") == ["f1", "f2"], str(executor.captured_params))
    check("excel_tool 携带 history", "history" in executor.captured_params)

    class SummaryFakeTool:
        name = "summary_tool"

        async def run(self, params):
            return
            yield  # pragma: no cover

    summary_tool = SummaryFakeTool()
    summary_executor = FakeExecutor()

    agent2 = AssistantAgent(db=SimpleNamespace(), conversation_id="c2")
    agent2.memory = FakeMemory()
    agent2.executor = summary_executor

    async def fake_summary_recognize(message):
        return IntentResult(intent=IntentType.SUMMARY, params={}, source="rule")

    fake_registry2 = MagicMock()
    fake_registry2.get.return_value = summary_tool

    with patch("app.agents.assistant_agent.IntentRecognizer", return_value=SimpleNamespace(recognize=fake_summary_recognize)), \
         patch("app.agents.assistant_agent.get_registry", return_value=fake_registry2):
        async for _ in agent2.run_stream({"message": "总结会议纪要", "file_ids": ["f-doc"], "owner_id": "o1"}):
            pass

    check(
        "summary_tool 注入 file_ids",
        summary_executor.captured_params.get("file_ids") == ["f-doc"],
        str(summary_executor.captured_params),
    )

    # ToolCallingExecutor 层：context 注入 params["_ctx"]（assistant_agent 只传上下文给 executor）
    from app.agents.tool_calling import ToolCallingExecutor

    class CapTool:
        name = "cap_tool"
        result = None

        async def run(self, params):
            self.seen_ctx = params.get("_ctx")
            yield "ok"

    cap = CapTool()
    ex = ToolCallingExecutor()
    ctx = SimpleNamespace(owner_id="o1", conversation_id="c1", history=[], db=None)
    async for _ in ex.execute_stream(cap, {}, ctx):
        pass
    check("executor 注入 _ctx", ex.last_tool.seen_ctx is ctx)


async def test_robustness() -> None:
    """健壮性回归：并发隔离 / 非法参数防御 / 非 dict 结构防御。"""
    from pathlib import Path

    from app.agents.tool_calling import ToolCallingExecutor
    from app.services import llm_service, ppt_service

    # 1. 并发隔离：共享单例 self.result 不被并发请求串台
    class StatefulTool:
        name = "stateful_tool"
        description = ""
        params_schema = {}

        def __init__(self):
            self.result = None

        async def run(self, params):
            tag = params.get("payload", "")
            self.result = SimpleNamespace(data={"tag": tag}, artifacts=[], next_action=None)
            yield tag

    shared = StatefulTool()

    async def one(ex, tag):
        async for _ in ex.execute_stream(shared, {"payload": tag}):
            pass
        return ex.last_record.result.data["tag"]

    t1, t2 = await asyncio.gather(
        one(ToolCallingExecutor(), "A"), one(ToolCallingExecutor(), "B")
    )
    check("并发隔离 各自 result 不串", t1 == "A" and t2 == "B", f"{t1},{t2}")

    # 2. PptTool pages 非法值 → 默认 8 不崩
    from app.agents import tools as tools_module
    from app.agents.tools import PptTool

    tool = PptTool()
    calls = []

    async def fake_outline(*a, **k):
        calls.append(a)
        return {"title": "t", "slides": [{"title": "s1", "content": "c1"}]}

    with patch.object(tools_module, "generate_outline", fake_outline), \
         patch.object(ppt_service, "build_ppt_from_outline", return_value=None), \
         patch.object(ppt_service, "upload_ppt_artifact", return_value={"url": "u"}):
        async for _ in tool.run({"title": "x", "pages": "abc"}):
            pass
    check("PptTool pages 非法值不崩", bool(calls) and calls[0][1] == 8, str(calls))

    # 3. intent LLM params 非 dict → 回落 {}
    async def fake_chat_json(prompt, *, system):
        return '{"intent": "ppt_tool", "params": "abc"}'

    with patch.object(llm_service, "chat_json", fake_chat_json):
        r = await IntentRecognizer([{"role": "user", "content": "做个PPT"}])._recognize_llm("做个PPT")
    check("intent params 非 dict 回落", r.params == {}, str(r.params))

    # 4. llm_service history 含非 dict 元素不崩
    chars = llm_service._history_chars(["hello", {"role": "user", "content": "world"}], "")
    check("history 非 dict 元素预算不崩", chars == 10, str(chars))
    msgs = llm_service._to_lc_messages(["plain"], system="")
    check("history 非 dict 元素转消息不崩", len(msgs) == 2, str(len(msgs)))

    # 5. _extract_json 非 dict → ValueError（拒绝异常结构）
    try:
        ppt_service._extract_json('["a"]')
        ok = False
    except ValueError:
        ok = True
    check("_extract_json 非 dict 拒绝", ok)

    # 6. build_ppt_from_outline slides 异常结构 → fallback 不崩
    path, _warn = ppt_service.build_ppt_from_outline({"title": "t", "slides": ["not-a-dict", None]})
    check("slides 非 dict 元素过滤不崩", path is not None and path.suffix == ".pptx", str(path))
    if path and path.exists():
        path.unlink()

    # 7. _extract_payload 异常响应防御
    from app.agents.cross_agent_tools import _extract_payload

    class RList:
        def json(self):
            return ["list"]

    class RBad:
        def json(self):
            raise ValueError("bad")

    class ROk:
        def json(self):
            return {"code": 0, "data": {"a": 1}}

    check("_extract_payload 非 dict json", _extract_payload(RList()) == {})
    check("_extract_payload 非 json", _extract_payload(RBad()) == {})
    check("_extract_payload 正常", _extract_payload(ROk()) == {"a": 1})


async def main() -> None:
    await test_intent()
    await test_cross_agent_tools()
    await test_chat_once_str()
    await test_file_ids_injection()
    await test_robustness()
    print(f"\n结果: {PASSED} PASS / {FAILED} FAIL")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    asyncio.run(main())