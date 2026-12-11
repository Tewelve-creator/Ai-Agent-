"""考勤 Agent / Tool 统一 TaskResult.data 结构。"""

from __future__ import annotations

from typing import Any


def attendance_payload(
    *,
    action: str,
    scope: str,
    data: dict[str, Any] | list[Any] | None = None,
    summary: str = "",
    insights: list[str] | None = None,
    links: list[dict[str, str]] | None = None,
    skip_auto_docx: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "type": "attendance",
        "action": action,
        "scope": scope,
        "data": data if data is not None else {},
        "summary": summary or "",
        "insights": list(insights or []),
        "links": links
        or [
            {"path": "/attendance", "label": "去考勤中心"},
        ],
    }
    if skip_auto_docx:
        out["skip_auto_docx"] = True
    return out
