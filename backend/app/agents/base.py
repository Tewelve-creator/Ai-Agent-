"""Agent 与 Tool 统一协议。

所有专业能力封装为 Tool，统一输入输出协议：
- 输入：params: dict（结构化参数，由意图识别器抽取）
- 输出：AsyncIterator[str]（流式文本），执行器汇总为 ToolResult
- 元数据：name / description / params_schema，供 Orchestrator、LangGraph、前端暴露

Assistant 不负责具体业务实现，只做意图识别与路由（Agent Orchestrator）。
Tool Calling 由 ToolCallingExecutor 统一执行。
"""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class ToolContext:
    """Tool 执行上下文：一次对话请求内的环境信息（由执行器注入 params["_ctx"]）。"""

    conversation_id: str
    owner_id: str = ""
    history: list[dict[str, str]] = field(default_factory=list)
    db: Any = None  # AsyncSession，可选
    role: str = ""  # 体验 RBAC 角色


@dataclass
class ToolResult:
    """Tool 执行后的汇总结果（Agent 统一协议中的 output / artifacts）。"""

    full_text: str = ""
    data: dict | None = None
    artifacts: list = field(default_factory=list)
    next_action: str | None = None


@dataclass
class ToolCallRecord:
    """一次 Tool 调用的执行记录（监控/审计/日志用）。"""

    tool_name: str
    started_at: datetime
    elapsed_ms: int
    success: bool
    chars_out: int = 0
    error: str | None = None
    result: ToolResult | None = None


class BaseTool(ABC):
    """所有 Tool 必须继承本类，保证可被 Orchestrator / LangGraph 统一调用。"""

    name: str = ""
    description: str = ""
    # 参数 JSON Schema（用于元数据暴露与参数校验）
    params_schema: dict[str, Any] = field(default_factory=dict)
    # 执行完成后的结构化结果（data/artifacts/next_action），可选；executor 会合并进 ToolResult
    result: "ToolResult | None" = None
    # 可选：覆盖执行器默认超时（秒）。生图等长耗时工具应显式设置。
    timeout_seconds: int | None = None

    @abstractmethod
    async def run(self, params: dict) -> AsyncIterator[str]:
        """执行工具，流式产出文本片段。上下文经 params["_ctx"]（ToolContext）注入。"""

    def metadata(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "params_schema": self.params_schema,
        }


class ToolRegistry:
    """Tool 注册表：Orchestrator 通过 name 路由到对应 Tool。"""

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> BaseTool | None:
        return self._tools.get(name)

    def all(self) -> list[BaseTool]:
        return list(self._tools.values())

    def metadata(self) -> list[dict[str, Any]]:
        return [tool.metadata() for tool in self.all()]


_registry: ToolRegistry | None = None


def get_registry() -> ToolRegistry:
    global _registry
    if _registry is None:
        _registry = ToolRegistry()
    return _registry