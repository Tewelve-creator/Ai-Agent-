"""多 Agent 编排 → Excel / PPT 模块 API。"""

from __future__ import annotations

from typing import Any

from app.agents.orchestrator.http_client import ModuleApiError, api_prefix, request_json


def excel_agent(
    *,
    owner_id: str,
    action: str,
    params: dict[str, Any],
    task_id: str | None = None,
) -> dict[str, Any]:
    """调用 POST /excel/agent，返回 TaskResult 形态 dict。"""
    return request_json(
        "POST",
        f"{api_prefix()}/excel/agent",
        owner_id=owner_id,
        json_body={"task_id": task_id, "action": action, "params": params},
    )


def generate_ppt(
    *,
    owner_id: str,
    title: str,
    pages: int = 6,
    style: str = "科技蓝",
    bullets: list[str] | None = None,
    reference_text: str = "",
    with_images: bool = False,
) -> dict[str, Any]:
    # 多 Agent 内嵌 TestClient 调用时，自动配图的外网拉取易卡死整次协同，默认关闭配图。
    payload = request_json(
        "POST",
        f"{api_prefix()}/ppt/generate",
        owner_id=owner_id,
        json_body={
            "title": title,
            "pages": pages,
            "style": style,
            "bullets": bullets or [],
            "reference_text": reference_text,
            "with_images": with_images,
        },
    )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ModuleApiError("PPT 生成返回格式异常")
    return data
