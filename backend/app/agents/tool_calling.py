"""Tool Calling（工具调用框架）。

统一执行入口：任何 Tool 都通过 ToolCallingExecutor 调用，保证：
- 上下文注入（ToolContext → params["_ctx"]）
- 执行计时与调用记录（ToolCallRecord，监控/审计/日志）
- 异常捕获与结构化错误
- 结果汇总（ToolResult：full_text / data / artifacts / next_action）
- 工具元数据暴露（list_tools），供 Orchestrator、LangGraph、前端使用
"""

import asyncio
import copy
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from time import perf_counter

from app.agents.base import (
    BaseTool,
    ToolCallRecord,
    ToolContext,
    ToolRegistry,
    ToolResult,
    get_registry,
)

logger = logging.getLogger("agents.tool_calling")

# 单个 Tool 的执行超时（秒），防止工具卡死拖垮整个对话
DEFAULT_TOOL_TIMEOUT_SECONDS = 180


class ToolCallingExecutor:
    """Tool Calling 统一执行器。"""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        timeout_seconds: int = DEFAULT_TOOL_TIMEOUT_SECONDS,
    ) -> None:
        self.registry = registry or get_registry()
        self.timeout_seconds = timeout_seconds
        self.records: list[ToolCallRecord] = []
        self._last_record: ToolCallRecord | None = None
        self._last_tool: BaseTool | None = None

    # ── 元数据 ──
    def list_tools(self) -> list[dict]:
        """返回全部可用 Tool 的元数据（名称/描述/参数 Schema）。"""
        return self.registry.metadata()

    # ── 统一执行入口 ──
    async def execute_stream(
        self,
        tool: BaseTool,
        params: dict,
        context: ToolContext | None = None,
    ) -> AsyncIterator[str]:
        """执行 Tool 并流式返回文本；结果可通过 last_record / last_tool 获取。

        并发安全：注册表中的 Tool 为全局单例（含 result 等实例状态），
        这里对每次调用做浅拷贝，隔离并发请求间对 self.result 的写竞争。
        """
        start = perf_counter()
        started_at = datetime.now()
        chunks: list[str] = []
        # 每次调用独立实例，避免并发请求共享 self.result 造成结果串台
        tool = copy.copy(tool)
        self._last_tool = tool
        # 生图等长耗时工具可在 Tool.timeout_seconds 覆盖默认超时
        effective_timeout = int(
            getattr(tool, "timeout_seconds", None) or self.timeout_seconds or DEFAULT_TOOL_TIMEOUT_SECONDS
        )
        gen = None

        try:
            # 上下文注入：params["_ctx"]
            if context is not None:
                params = {**params, "_ctx": context}

            gen = tool.run(params)
            while True:
                elapsed = perf_counter() - start
                remaining = effective_timeout - elapsed
                if remaining <= 0:
                    raise TimeoutError(
                        f"工具 {tool.name} 执行超时（>{effective_timeout}s）"
                    )
                try:
                    piece = await asyncio.wait_for(gen.__anext__(), timeout=remaining)
                except StopAsyncIteration:
                    break
                except asyncio.TimeoutError as exc:
                    raise TimeoutError(
                        f"工具 {tool.name} 执行超时（>{effective_timeout}s）"
                    ) from exc
                chunks.append(piece)
                yield piece
        except TimeoutError as exc:
            # P1：超时前关闭生成器，触发 tool.finally；若已有部分 artifacts 则保留挂载
            if gen is not None:
                try:
                    await gen.aclose()
                except Exception:  # noqa: BLE001
                    logger.debug("[tool-call] %s aclose after timeout failed", tool.name, exc_info=True)
            elapsed_ms = int((perf_counter() - start) * 1000)
            full_text = "".join(chunks)
            tool_result = getattr(tool, "result", None)
            arts = getattr(tool_result, "artifacts", None) if tool_result is not None else None
            if arts:
                note = f"\n（执行超时，已保留已生成的 {len(arts)} 个产物）"
                if tool_result is not None:
                    tool_result.full_text = (full_text + note).strip()
                    data = getattr(tool_result, "data", None)
                    if isinstance(data, dict):
                        data = {**data, "partial": True, "timed_out": True}
                        tool_result.data = data
                else:
                    tool_result = ToolResult(full_text=(full_text + note).strip(), artifacts=list(arts))
                record = ToolCallRecord(
                    tool_name=tool.name,
                    started_at=started_at,
                    elapsed_ms=elapsed_ms,
                    success=False,
                    chars_out=len(tool_result.full_text or ""),
                    result=tool_result,
                    error=str(exc),
                )
                self.records.append(record)
                self._last_record = record
                logger.warning(
                    "[tool-call] %s 超时但保留 %d 个产物（partial） %.0fms: %s",
                    tool.name,
                    len(arts),
                    elapsed_ms,
                    exc,
                )
                yield note
                return
            record = ToolCallRecord(
                tool_name=tool.name,
                started_at=started_at,
                elapsed_ms=elapsed_ms,
                success=False,
                chars_out=0,
                error=str(exc),
            )
            self.records.append(record)
            logger.error("[tool-call] %s 执行超时 %.0fms: %s", tool.name, elapsed_ms, exc)
            self._last_record = record
            raise
        except Exception as exc:
            if gen is not None:
                try:
                    await gen.aclose()
                except Exception:  # noqa: BLE001
                    pass
            elapsed_ms = int((perf_counter() - start) * 1000)
            record = ToolCallRecord(
                tool_name=tool.name,
                started_at=started_at,
                elapsed_ms=elapsed_ms,
                success=False,
                chars_out=0,
                error=str(exc),
            )
            self.records.append(record)
            logger.error("[tool-call] %s 执行失败 %.0fms: %s", tool.name, elapsed_ms, exc)
            self._last_record = record
            raise
        else:
            elapsed_ms = int((perf_counter() - start) * 1000)
            full_text = "".join(chunks)
            # 合并 Tool 声明的结构化结果（data/artifacts/next_action）
            tool_result = getattr(tool, "result", None)
            if tool_result is not None:
                tool_result.full_text = full_text
            else:
                tool_result = ToolResult(full_text=full_text)
            record = ToolCallRecord(
                tool_name=tool.name,
                started_at=started_at,
                elapsed_ms=elapsed_ms,
                success=True,
                chars_out=len(full_text),
                result=tool_result,
            )
            self.records.append(record)
            self._last_record = record
            logger.info(
                "[tool-call] %s 成功 %.0fms, 输出 %d 字符",
                tool.name,
                elapsed_ms,
                len(full_text),
            )

    @property
    def last_record(self) -> ToolCallRecord | None:
        return getattr(self, "_last_record", None)

    @property
    def last_tool(self) -> BaseTool | None:
        return getattr(self, "_last_tool", None)

    async def execute(
        self,
        tool: BaseTool,
        params: dict,
        context: ToolContext | None = None,
    ) -> ToolCallRecord:
        """一次性执行（非流式）：等工具结束后返回调用记录（含汇总结果）。"""
        chunks: list[str] = []
        async for piece in self.execute_stream(tool, params, context):
            chunks.append(piece)
        record = self.last_record
        if record is not None and record.result is not None:
            record.result.full_text = "".join(chunks)
        return record