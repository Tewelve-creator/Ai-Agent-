"""Excel 核心业务逻辑（王瑞负责）。

设计原则：所有确定性计算（读取 / 预览 / 统计 / 图表）都用 Pandas 完成，
LLM 只负责后续的理解与解释，不参与精确计算。
"""
import io
from pathlib import Path
from typing import Any, BinaryIO, Union

import numpy as np
import pandas as pd

# 支持的文件扩展名（.xls 需要额外 xlrd 依赖，暂不支持）
ALLOWED_EXTENSIONS = {".xlsx", ".xlsm", ".csv"}


class ExcelError(Exception):
    """Excel 模块业务异常，由 endpoint 层统一转为 HTTP 400。"""


def get_sheet_names(path: Path) -> list[str]:
    """返回工作簿所有 Sheet 名称；CSV 无多 Sheet 概念，统一返回 Sheet1。"""
    if path.suffix.lower() == ".csv":
        return ["Sheet1"]
    workbook = pd.ExcelFile(path, engine="openpyxl")
    return list(workbook.sheet_names)


def active_sheet(path: Path) -> str:
    """返回默认（第一个）Sheet 名称。"""
    names = get_sheet_names(path)
    return names[0] if names else "Sheet1"


def resolve_sheet(path: Path, sheet: str | None = None) -> str:
    """解析实际要读取的 Sheet 名称，并校验存在性。"""
    resolved = sheet or active_sheet(path)
    if path.suffix.lower() != ".csv" and resolved not in get_sheet_names(path):
        raise ExcelError(f"Sheet 不存在: {resolved}")
    return resolved


def read_sheet(path: Path, sheet: str | None = None) -> pd.DataFrame:
    """读取指定 Sheet 为 DataFrame。"""
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path)
    resolved = resolve_sheet(path, sheet)
    return pd.read_excel(path, sheet_name=resolved, engine="openpyxl")


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """列名统一转字符串，并处理重名列（加 _2/_3 后缀），避免取值歧义。"""
    seen: dict[str, int] = {}
    names: list[str] = []
    for col in df.columns:
        name = str(col)
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0
        names.append(name)
    df.columns = names
    return df


def _cell_to_json(value: Any) -> Any:
    """单元格值转 JSON 可序列化类型：NaN/NaT→None，时间→ISO 字符串，numpy 标量→原生类型。"""
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """DataFrame 转前端表格行数据（逐行做 JSON 安全转换）。"""
    cols = [str(c) for c in df.columns]
    object_df = df.astype(object)
    records: list[dict[str, Any]] = []
    for _, row in object_df.iterrows():
        records.append({col: _cell_to_json(row[col]) for col in cols})
    return records


def preview_sheet(
    path: Path,
    sheet: str | None = None,
    page: int = 1,
    page_size: int = 50,
    sort_by: str | None = None,
    sort_order: str = "asc",
) -> dict:
    """分页返回表格数据，支持单列排序（混合类型列降级为字符串排序）。"""
    df = _normalize_columns(read_sheet(path, sheet))
    total = len(df)

    if sort_by and sort_by in df.columns:
        ascending = sort_order != "desc"
        try:
            df = df.sort_values(by=sort_by, ascending=ascending, kind="mergesort")
        except (TypeError, ValueError):
            # 混合类型（如数字+文本）无法直接排序，按字符串兜底
            df = df.sort_values(
                by=sort_by, ascending=ascending, key=lambda s: s.astype(str), kind="mergesort"
            )

    page = max(int(page), 1)
    page_size = min(max(int(page_size), 1), 500)
    start = (page - 1) * page_size
    subset = df.iloc[start : start + page_size]

    return {
        "sheet": resolve_sheet(path, sheet),
        "total": total,
        "page": page,
        "page_size": page_size,
        "columns": [{"key": str(c), "title": str(c)} for c in df.columns],
        "rows": _records(subset),
    }


def compute_stats(path: Path, sheet: str | None = None) -> dict:
    """计算整体与逐列统计指标（行数、列数、空值率、类型、唯一值、数值分布等）。"""
    df = _normalize_columns(read_sheet(path, sheet))
    resolved = resolve_sheet(path, sheet)
    row_count = len(df)
    col_count = len(df.columns)

    column_stats: list[dict[str, Any]] = []
    missing_total = 0
    for col in df.columns:
        series = df[col]
        missing = int(series.isna().sum())
        missing_total += missing
        info: dict[str, Any] = {
            "name": str(col),
            "dtype": str(series.dtype),
            "missing": missing,
            "missing_rate": round(missing / row_count, 4) if row_count else 0.0,
            "unique_count": int(series.nunique(dropna=True)),
        }
        if row_count > 0 and pd.api.types.is_numeric_dtype(series):
            info["numeric"] = {
                "min": _cell_to_json(series.min()),
                "max": _cell_to_json(series.max()),
                "mean": round(float(series.mean()), 4) if pd.notna(series.mean()) else None,
                "median": round(float(series.median()), 4) if pd.notna(series.median()) else None,
                "std": round(float(series.std()), 4) if pd.notna(series.std()) else None,
            }
        else:
            value_counts = series.dropna().value_counts()
            if len(value_counts):
                info["top_value"] = _cell_to_json(value_counts.index[0])
                info["top_count"] = int(value_counts.iloc[0])
        column_stats.append(info)

    total_cells = row_count * col_count
    return {
        "sheet": resolved,
        "row_count": row_count,
        "col_count": col_count,
        "missing_total": missing_total,
        "missing_rate": round(missing_total / total_cells, 4) if total_cells else 0.0,
        "columns": column_stats,
    }


def build_chart_data(
    path: Path,
    sheet: str | None = None,
    chart_type: str = "bar",
    x_column: str | None = None,
    y_columns: list[str] | None = None,
    limit: int = 50,
) -> dict:
    """构造 ECharts 图表数据（柱状图 / 折线图）。

    取前 limit 行作为 X 轴，Y 轴列强制转数值（无法转的置为 None，图表中显示为断点）。
    """
    df = _normalize_columns(read_sheet(path, sheet))
    resolved = resolve_sheet(path, sheet)
    limit = min(max(int(limit or 50), 1), 500)

    cols = [str(c) for c in df.columns]
    x_col = x_column if x_column in cols else (cols[0] if cols else "")
    y_cols = [c for c in (y_columns or []) if c in cols]
    if not y_cols:
        # 默认 Y 轴优先选数值列（排除 X 轴列），保证默认图表就有数据；
        # 数值列可能是 datetime（含时间）或 object（含 NaN 的混合列），需放宽判断
        numeric_candidates = [
            c
            for c in cols
            if c != x_col
            and (
                pd.api.types.is_numeric_dtype(df[c])
                or pd.api.types.is_datetime64_any_dtype(df[c])
                or str(df[c].dtype) in ("object", "string")
            )
            and pd.to_numeric(df[c].head(limit), errors="coerce").notna().any()
        ]
        y_cols = numeric_candidates[:2] if numeric_candidates else ([cols[0]] if cols else [])

    subset = df.head(limit)
    x_data = [_cell_to_json(v) for v in subset[x_col].tolist()] if x_col else []

    series = []
    for col in y_cols:
        numeric = pd.to_numeric(subset[col], errors="coerce")
        series.append({"name": col, "data": [_cell_to_json(v) for v in numeric.tolist()]})

    return {
        "sheet": resolved,
        "chart_type": chart_type if chart_type in {"bar", "line"} else "bar",
        "x_column": x_col,
        "x_data": x_data,
        "series": series,
        "limit": limit,
    }


def inspect_excel(source: Union[Path, BinaryIO, io.BytesIO]) -> dict[str, Any]:
    """结构检查：兼容文件路径与 BytesIO，供助手 ExcelTool /inspect 调用。"""
    if isinstance(source, (str, Path)):
        path = Path(source)
        names = get_sheet_names(path)
        sheet = names[0] if names else "Sheet1"
        df = _normalize_columns(read_sheet(path, sheet))
    else:
        workbook = pd.ExcelFile(source, engine="openpyxl")
        names = list(workbook.sheet_names)
        sheet = names[0] if names else "Sheet1"
        df = _normalize_columns(pd.read_excel(workbook, sheet_name=sheet, engine="openpyxl"))
    preview = df.head(200)
    return {
        "sheets": names,
        "active_sheet": sheet,
        "row_count": int(len(df)),
        "col_count": int(len(df.columns)),
        "columns": [str(c) for c in df.columns],
        "preview_rows": _records(preview),
        "dtypes": {str(c): str(df[c].dtype) for c in df.columns},
    }


def _fallback_table_spec(prompt: str, rows: int) -> dict[str, Any]:
    """未配置 LLM 时的规则模板，保证仍能生成可用表格。"""
    text = (prompt or "").strip()
    sheet = "数据表"
    columns = ["序号", "名称", "类别", "数量", "金额", "日期", "备注"]
    if any(k in text for k in ("报销", "差旅", "费用")):
        sheet = "差旅报销明细"
        columns = ["日期", "申请人", "部门", "出差事由", "交通费", "住宿费", "补助", "合计", "备注"]
    elif any(k in text for k in ("员工", "人事", "花名册")):
        sheet = "员工花名册"
        columns = ["工号", "姓名", "部门", "岗位", "入职日期", "手机号", "邮箱", "状态"]
    elif any(k in text for k in ("库存", "物料", "仓库")):
        sheet = "库存清单"
        columns = ["物料编码", "物料名称", "规格", "单位", "库存数量", "安全库存", "仓位", "备注"]
    elif any(k in text for k in ("销售", "订单", "客户")):
        sheet = "销售明细"
        columns = ["订单号", "客户", "产品", "数量", "单价", "金额", "下单日期", "状态"]
    elif "周报" in text or "项目" in text:
        sheet = "项目任务表"
        columns = ["任务", "负责人", "优先级", "进度%", "计划完成", "状态", "风险"]

    sample_rows: list[dict[str, Any]] = []
    for i in range(1, max(1, rows) + 1):
        row: dict[str, Any] = {}
        for col in columns:
            if col in {"序号", "工号"}:
                row[col] = f"{i:03d}"
            elif "日期" in col:
                row[col] = f"2024-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}"
            elif any(k in col for k in ("金额", "费用", "单价", "合计", "补助")):
                row[col] = round(100 + i * 37.5, 2)
            elif any(k in col for k in ("数量", "进度", "库存")):
                row[col] = i * 3
            elif col == "状态":
                row[col] = ["进行中", "已完成", "待开始"][i % 3]
            elif col in {"部门", "类别"}:
                row[col] = ["行政", "研发", "市场"][i % 3]
            else:
                row[col] = f"{col}{i}"
        sample_rows.append(row)

    return {
        "filename": f"{sheet}.xlsx",
        "sheet_name": sheet,
        "columns": columns,
        "rows": sample_rows,
        "notes": f"规则模板生成（未走 LLM）。需求摘要：{text[:80] or '通用表格'}",
    }


def _normalize_generate_spec(data: dict[str, Any], rows: int) -> dict[str, Any]:
    columns = [str(c).strip() for c in (data.get("columns") or []) if str(c).strip()]
    if not columns:
        raise ExcelError("模型未返回有效列名")
    columns = columns[:20]

    sheet_name = str(data.get("sheet_name") or "Sheet1").strip()[:40] or "Sheet1"
    filename = str(data.get("filename") or f"{sheet_name}.xlsx").strip()
    if not filename.lower().endswith(".xlsx"):
        filename = f"{filename}.xlsx"
    # 清理非法文件名字符
    for ch in '\\/:*?"<>|':
        filename = filename.replace(ch, "_")

    raw_rows = data.get("rows") or []
    if not isinstance(raw_rows, list):
        raw_rows = []
    normalized: list[dict[str, Any]] = []
    for item in raw_rows[: max(1, min(rows, 100))]:
        if not isinstance(item, dict):
            continue
        normalized.append({col: item.get(col, "") for col in columns})

    # 行数不足时补齐空行，便于用户直接填写
    while len(normalized) < max(1, min(rows, 100)):
        normalized.append({col: "" for col in columns})

    return {
        "filename": filename,
        "sheet_name": sheet_name,
        "columns": columns,
        "rows": normalized,
        "notes": str(data.get("notes") or ""),
    }


def build_xlsx_bytes(sheet_name: str, columns: list[str], rows: list[dict[str, Any]]) -> bytes:
    df = pd.DataFrame([{c: r.get(c, "") for c in columns} for r in rows], columns=columns)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name=sheet_name[:31] or "Sheet1", index=False)
    return buf.getvalue()


def generate_workbook_from_prompt(
    prompt: str,
    *,
    rows: int = 8,
    with_sample_data: bool = True,
) -> dict[str, Any]:
    """根据自然语言需求生成 Excel：优先 LLM，失败则规则模板。"""
    from app.services.llm_client import complete_json, last_llm_error, llm_configured
    from app.services.minio_storage import save_file

    text = (prompt or "").strip()
    if len(text) < 4:
        raise ExcelError("请描述更具体的表格需求（至少 4 个字）")
    rows = max(1, min(int(rows or 8), 50))

    system = (
        "你是企业办公 Excel 表格设计师。根据用户需求设计一张实用表格。"
        "输出 JSON 字段："
        "filename(字符串,xlsx),"
        "sheet_name(字符串),"
        "columns(字符串数组,3-12列),"
        "rows(对象数组,每行键必须与 columns 一致),"
        "notes(字符串,设计说明)。"
        "列名用中文；数据要真实可信；不要输出 Markdown。"
    )
    user = (
        f"需求：{text}\n"
        f"示例行数：{rows if with_sample_data else 0}\n"
        f"{'请填充贴近业务的示例数据。' if with_sample_data else 'rows 可为空数组，只保留表头结构。'}"
    )

    llm_used = False
    raw = complete_json(system, user) if llm_configured() else None
    if raw:
        try:
            spec = _normalize_generate_spec(raw, rows if with_sample_data else max(1, min(rows, 5)))
            if not with_sample_data:
                spec["rows"] = [{c: "" for c in spec["columns"]} for _ in range(max(3, min(rows, 10)))]
            llm_used = True
        except ExcelError:
            spec = _normalize_generate_spec(_fallback_table_spec(text, rows), rows)
    else:
        spec = _normalize_generate_spec(_fallback_table_spec(text, rows), rows)
        if not with_sample_data:
            spec["rows"] = [{c: "" for c in spec["columns"]} for _ in range(max(3, min(rows, 10)))]

    payload = build_xlsx_bytes(spec["sheet_name"], spec["columns"], spec["rows"])
    meta = save_file(payload, spec["filename"], prefix="excel")

    preview_rows = spec["rows"][:10]
    return {
        "file_id": meta["file_id"],
        "filename": spec["filename"],
        "size": len(payload),
        "stored": meta["stored"],
        "sheet_names": [spec["sheet_name"]],
        "active_sheet": spec["sheet_name"],
        "columns": spec["columns"],
        "row_count": len(spec["rows"]),
        "preview_rows": preview_rows,
        "notes": spec.get("notes") or "",
        "llm_generated": llm_used,
        "llm_error": None if llm_used else last_llm_error(),
        "download_path": f"/api/v1/excel/download?file_id={meta['file_id']}",
    }

