"""Excel Agent（王瑞负责）。

职责：接收任务请求（action + params），调用 excel_service / data_service 完成确定性计算，
按统一 TaskResult 格式返回。LLM 仅用于洞察报告与问答的解释/润色（未配置时走规则引擎）。

支持 action：generate / sheets / preview / stats / chart / clean / trend / nl_query / insight

统一返回格式：
{
  "task_id": "task_xxx",
  "agent": "excel_agent",
  "status": "queued | running | waiting | success | failed",
  "output": {...},
  "artifacts": [...],
  "next_action": null
}
"""
from typing import Any
from uuid import uuid4

from app.schemas.common import TaskResult
from app.services import data_service, excel_service
from app.services.minio_storage import load_file


def _result(task_id: str, *, status: str, output: dict[str, Any]) -> TaskResult:
    return TaskResult(
        task_id=task_id,
        agent="excel_agent",
        status=status,
        output=output,
        artifacts=[],
        next_action=None,
    )


def run_excel_task(task_id: str, action: str, params: dict[str, Any]) -> TaskResult:
    """执行 Excel Agent 任务，返回统一 TaskResult。"""
    task_id = task_id or f"task_{uuid4().hex[:10]}"

    # AI 生成表格：无需预先上传 file_id
    if action in {"generate", "create"}:
        prompt = str(params.get("prompt") or params.get("requirement") or "").strip()
        if not prompt:
            return _result(task_id, status="failed", output={"error": "缺少参数 prompt"})
        try:
            output = excel_service.generate_workbook_from_prompt(
                prompt,
                rows=int(params.get("rows", 8)),
                with_sample_data=bool(params.get("with_sample_data", True)),
            )
            return _result(task_id, status="success", output=output)
        except Exception as exc:  # noqa: BLE001
            return _result(task_id, status="failed", output={"error": f"生成失败: {exc}"})

    file_id = params.get("file_id")
    if not file_id:
        return _result(task_id, status="failed", output={"error": "缺少参数 file_id"})

    try:
        path = load_file(file_id)
    except FileNotFoundError as exc:
        return _result(task_id, status="failed", output={"error": str(exc)})

    sheet = params.get("sheet")
    try:
        if action == "sheets":
            output: dict[str, Any] = {
                "sheet_names": excel_service.get_sheet_names(path),
                "active_sheet": excel_service.resolve_sheet(path, sheet),
            }
        elif action == "preview":
            output = excel_service.preview_sheet(
                path,
                sheet,
                int(params.get("page", 1)),
                int(params.get("page_size", 50)),
                params.get("sort_by"),
                params.get("sort_order", "asc"),
            )
        elif action == "stats":
            output = excel_service.compute_stats(path, sheet)
        elif action == "chart":
            output = excel_service.build_chart_data(
                path,
                sheet,
                params.get("chart_type", "bar"),
                params.get("x_column"),
                params.get("y_columns"),
                int(params.get("limit", 50)),
            )
        elif action == "clean":
            output = data_service.clean_data(
                path,
                sheet,
                missing_strategy=params.get("missing_strategy", "none"),
                missing_columns=params.get("missing_columns"),
                fill_value=params.get("fill_value"),
                outlier_strategy=params.get("outlier_strategy", "none"),
                outlier_columns=params.get("outlier_columns"),
                outlier_threshold=float(params.get("outlier_threshold", 3.0)),
                limit=int(params.get("limit", 100)),
            )
        elif action == "trend":
            output = data_service.trend_analysis(
                path,
                sheet,
                time_column=params.get("time_column"),
                value_columns=params.get("value_columns"),
                period=params.get("period", "month"),
                agg=params.get("agg", "sum"),
            )
        elif action == "nl_query":
            output = data_service.nl_query(path, sheet, str(params.get("question", "")))
        elif action == "insight":
            output = data_service.generate_insight(path, sheet)
        else:
            return _result(
                task_id, status="failed", output={"error": f"未知 action: {action}"}
            )
    except Exception as exc:  # noqa: BLE001 - Agent 统一收口错误
        return _result(task_id, status="failed", output={"error": f"执行失败: {exc}"})

    return _result(task_id, status="success", output=output)
