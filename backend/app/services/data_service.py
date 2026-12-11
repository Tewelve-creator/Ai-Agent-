"""数据分析核心业务逻辑（王瑞负责，第二阶段 AI 能力）。

设计原则（与任务书一致）：
- 所有精确计算（清洗 / 趋势 / 聚合 / 统计）全部用 Pandas 完成，绝不把 Excel 交给 LLM 计算。
- LLM 只做「理解 / 解释」：洞察报告、问答的自然语言润色。
- LLM 未配置（.env 中 LLM_API_KEY 为空）时，自动降级为规则引擎，保证功能可用。

提供能力：
- clean_data        数据清洗（缺失值处理 + 异常值检测）
- trend_analysis    趋势分析（按日/周/月/季聚合 + 环比 + 同比）
- nl_query          自然语言查询（中文问题 → 意图识别 → Pandas 计算）
- generate_insight  AI 洞察报告（规则模板打底 + LLM 润色）
"""
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.core.config import settings
from app.services import excel_service
from app.services.excel_service import ExcelError

# 常用聚合指标名（供意图识别复用；filter 需先于 count/nunique，避免"大于X有多少条"误判为计数）
_INTENT_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("max", ("最大", "最高", "峰值", "极大")),
    ("min", ("最小", "最低", "极小")),
    ("mean", ("平均", "均值")),
    ("sum", ("总和", "合计", "总共", "总额", "总计")),
    ("top", ("top", "前", "排名", "排行", "最多", "最好")),
    ("trend", ("趋势", "走势", "增长", "变化", "环比", "同比")),
    ("group", ("各", "每", "分组", "按")),
    ("filter", ("大于", "小于", "等于", "超过", "低于", "不低于", "不超过")),
    ("count", ("行数", "条数", "计数", "一共有多少")),
    ("nunique", ("去重", "多少种", "几种", "几个不同", "唯一")),
]

# 周期中文名（用于回答文案）
_PERIOD_CN = {"day": "日", "week": "周", "month": "月", "quarter": "季度"}


def _read_df(path: Path, sheet: str | None = None) -> tuple[pd.DataFrame, str]:
    """读取 Sheet 并规范化列名，返回 (df, 实际 sheet 名)。"""
    df = excel_service._normalize_columns(excel_service.read_sheet(path, sheet))
    return df, excel_service.resolve_sheet(path, sheet)


def _to_numeric(series: pd.Series) -> pd.Series:
    """把序列转为数值；若是百分比字符串（如 '97.8%'）则去掉 '%' 后再转。"""
    num = pd.to_numeric(series, errors="coerce")
    if num.notna().any():
        return num
    cleaned = series.astype(str).str.replace("%", "", regex=False).str.strip()
    return pd.to_numeric(cleaned, errors="coerce")


def _is_pct_col(series: pd.Series) -> bool:
    """判断该列是否呈现为百分比（含 '%' 字符）。"""
    try:
        return bool(series.astype(str).str.contains("%").any())
    except Exception:  # noqa: BLE001
        return False


def _numeric_columns(df: pd.DataFrame) -> list[str]:
    """返回可聚合的数值列名（含百分比字符串列，时间列除外）。"""
    result = []
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            continue
        if _to_numeric(df[col]).notna().any():
            result.append(str(col))
    return result


def _time_columns(df: pd.DataFrame) -> list[str]:
    """返回可识别为时间的列名（datetime dtype 或字符串可解析）。"""
    result = []
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            result.append(str(col))
            continue
        if pd.api.types.is_object_dtype(df[col]) or pd.api.types.is_string_dtype(df[col]):
            sample = df[col].dropna().head(5)
            if len(sample) and pd.to_datetime(sample, errors="coerce").notna().mean() >= 0.8:
                result.append(str(col))
    return result


def _to_json(value: Any) -> Any:
    """复用 excel_service 的 JSON 安全转换。"""
    return excel_service._cell_to_json(value)


def clean_data(
    path: Path,
    sheet: str | None = None,
    *,
    missing_strategy: str = "none",
    missing_columns: list[str] | None = None,
    fill_value: float | str | None = None,
    outlier_strategy: str = "none",
    outlier_columns: list[str] | None = None,
    outlier_threshold: float = 3.0,
    limit: int = 100,
) -> dict:
    """数据清洗：缺失值处理 + 异常值检测。

    返回清洗前后对比报告与清洗后数据预览（只读分析，不写回原文件）。
    missing_strategy: none | fill_mean | fill_median | fill_constant | drop_rows
    outlier_strategy: none | zscore | iqr
    """
    df, resolved = _read_df(path, sheet)
    report: dict[str, Any] = {"missing": {}, "outlier": {}}

    # ---- 缺失值处理 ----
    before_missing = int(df.isna().sum().sum())
    filled = 0
    if missing_strategy != "none":
        targets = [c for c in (missing_columns or []) if c in df.columns]
        targets = targets or list(df.columns)  # 未指定列时作用于全部列
        for col in targets:
            col_missing = int(df[col].isna().sum())
            if col_missing == 0:
                continue
            if missing_strategy in ("fill_mean", "fill_median") and pd.api.types.is_numeric_dtype(
                df[col]
            ):
                value = df[col].mean() if missing_strategy == "fill_mean" else df[col].median()
                df[col] = df[col].fillna(value)
                filled += col_missing
            elif missing_strategy == "fill_constant":
                df[col] = df[col].fillna(fill_value)
                filled += col_missing
            elif missing_strategy == "drop_rows":
                df = df.dropna(subset=[col])
        # 重新统计（drop_rows 会减少行数，按处理后的结果统计）
        report["missing"] = {
            "strategy": missing_strategy,
            "before": before_missing,
            "after": int(df.isna().sum().sum()),
            "filled_cells": int(before_missing - df.isna().sum().sum()),
        }
    else:
        report["missing"] = {"strategy": "none", "before": before_missing, "after": before_missing, "filled_cells": 0}

    # ---- 异常值检测 ----
    outlier_rows: dict[int, dict[str, Any]] = {}
    if outlier_strategy != "none":
        targets = [c for c in (outlier_columns or []) if c in df.columns]
        targets = targets or _numeric_columns(df)
        for col in targets:
            numeric = pd.to_numeric(df[col], errors="coerce")
            valid = numeric.dropna()
            if len(valid) < 3:
                continue
            if outlier_strategy == "zscore":
                std = valid.std()
                if std and not np.isnan(std):
                    z = (numeric - valid.mean()) / std
                    mask = z.abs() > outlier_threshold
                else:
                    mask = pd.Series(False, index=df.index)
            else:  # iqr
                q1, q3 = valid.quantile(0.25), valid.quantile(0.75)
                iqr = q3 - q1
                if iqr and not np.isnan(iqr):
                    mask = (numeric < q1 - 1.5 * iqr) | (numeric > q3 + 1.5 * iqr)
                else:
                    mask = pd.Series(False, index=df.index)
            for idx in df.index[mask.fillna(False)]:
                outlier_rows.setdefault(idx, {})[col] = _to_json(numeric[idx])
        report["outlier"] = {
            "strategy": outlier_strategy,
            "detected_count": len(outlier_rows),
            "columns": targets,
        }
    else:
        report["outlier"] = {"strategy": "none", "detected_count": 0, "columns": []}

    # ---- 清洗结果预览（前 limit 行）----
    limit = min(max(int(limit or 100), 1), 500)
    subset = df.head(limit)
    return {
        "sheet": resolved,
        "report": report,
        "preview": {
            "total": len(df),
            "limit": limit,
            "columns": [{"key": str(c), "title": str(c)} for c in df.columns],
            "rows": excel_service._records(subset),
        },
        "outlier_rows": [{"row_index": idx + 1, "values": v} for idx, v in sorted(outlier_rows.items())],
    }


def trend_analysis(
    path: Path,
    sheet: str | None = None,
    *,
    time_column: str | None = None,
    value_columns: list[str] | None = None,
    period: str = "month",
    agg: str = "sum",
) -> dict:
    """趋势分析：按时间周期聚合，计算环比（mom）与同比（yoy）。

    period: day | week | month | quarter
    agg:    sum | mean
    返回聚合表 + ECharts 折线图数据 + 最近一期环比/同比摘要。
    """
    df, resolved = _read_df(path, sheet)

    # 自动识别时间列与数值列
    time_cols = _time_columns(df)
    time_col = time_column if time_column in df.columns else (time_cols[0] if time_cols else None)
    if time_col is None:
        raise ExcelError("未找到时间列，无法进行趋势分析")

    df[time_col] = pd.to_datetime(df[time_col], errors="coerce")
    df = df.dropna(subset=[time_col])

    if period not in ("day", "week", "month", "quarter"):
        period = "month"
    if agg not in ("sum", "mean"):
        agg = "sum"

    numeric_cols = _numeric_columns(df)
    value_cols = [c for c in (value_columns or []) if c in numeric_cols]
    value_cols = value_cols or numeric_cols[:2]

    # 按周期聚合（pandas 3.0 需要短频率别名）
    PERIOD_FREQ = {"day": "D", "week": "W", "month": "M", "quarter": "Q"}
    freq = PERIOD_FREQ.get(period, "M")
    per = df[time_col].dt.to_period(freq)
    grouped = df.groupby(per)[value_cols].agg(agg)

    # 环比（前一期）与同比（去年同期/上季）
    index_list = list(grouped.index)
    gap = 12 if period == "month" else (4 if period == "quarter" else None)
    position = {p: i for i, p in enumerate(index_list)}
    table_rows: list[dict[str, Any]] = []
    for i, p in enumerate(index_list):
        row: dict[str, Any] = {"period": str(p)}
        for col in value_cols:
            value = float(grouped.loc[p, col])
            prev_value = float(grouped.loc[index_list[i - 1], col]) if i > 0 else None
            mom = (value / prev_value - 1) * 100 if prev_value not in (None, 0) else None
            yoy = None
            if gap is not None:
                prev_period = position.get(p - gap)
                if prev_period is not None:
                    yoy_value = float(grouped.loc[index_list[prev_period], col])
                    yoy = (value / yoy_value - 1) * 100 if yoy_value not in (None, 0) else None
            row[col] = round(value, 2)
            row[f"{col}_mom"] = round(mom, 2) if mom is not None else None
            row[f"{col}_yoy"] = round(yoy, 2) if yoy is not None else None
        table_rows.append(row)

    # 折线图数据（X=period，每列一条线）
    series = []
    for col in value_cols:
        series.append({"name": col, "data": [r[col] for r in table_rows]})
    chart = {
        "chart_type": "line",
        "x_column": "period",
        "x_data": [r["period"] for r in table_rows],
        "series": series,
    }

    # 摘要：最近两期对比
    summary: dict[str, Any] = {}
    if len(table_rows) >= 2:
        last, prev = table_rows[-1], table_rows[-2]
        for col in value_cols:
            summary[col] = {
                "latest": last[col],
                "previous": prev[col],
                "mom": last[f"{col}_mom"],
            }

    return {
        "sheet": resolved,
        "time_column": time_col,
        "value_columns": value_cols,
        "period": period,
        "agg": agg,
        "rows": table_rows,
        "chart": chart,
        "summary": summary,
    }


def _extract_intent(question: str) -> str | None:
    """规则识别问题意图（按关键词命中优先级返回第一个匹配）。"""
    lower = question.lower()
    for intent, words in _INTENT_WORDS:
        if any(w in lower for w in words):
            return intent
    return None


def _mentioned_columns(question: str, df: pd.DataFrame) -> list[str]:
    """找出问题中出现的列名（按名称长度降序，避免短名误匹配）。"""
    lower = question.lower()
    return [c for c in sorted(map(str, df.columns), key=len, reverse=True) if c.lower() in lower]


def _extract_top_n(question: str, default: int = 5) -> int:
    """从「前N / Top N」问题中提取 N。"""
    match = re.search(r"(?:前|top)\s*(\d+)", question, flags=re.IGNORECASE)
    return int(match.group(1)) if match else default


def _format_value(value: Any, unit: str = "") -> str:
    """把数值格式化为可读文本，带百分比单位时拼接 '%'。"""
    if value is None:
        return "无"
    if unit == "%":
        return f"{value}%"
    return str(value)


def _answer_text(intent: str, question: str, result: dict[str, Any]) -> str:
    """把结构化计算结果拼装为中文回答（LLM 未配置时的规则解释）。"""
    col = result.get("column", "")
    value = result.get("value")
    total = result.get("total")
    unit = result.get("unit", "")
    if intent == "max":
        return f"「{col}」的最大值是 {_format_value(value, unit)}"
    if intent == "min":
        return f"「{col}」的最小值是 {_format_value(value, unit)}"
    if intent == "mean":
        return f"「{col}」的平均值是 {_format_value(value, unit)}"
    if intent == "sum":
        return f"「{col}」的总和是 {_format_value(value, unit)}"
    if intent == "count":
        return f"共有 {value} 行数据"
    if intent == "nunique":
        return f"「{col}」有 {value} 个不同的取值"
    if intent == "top":
        return f"「{col}」按「{result.get('sort_by', '值')}」排名的前 {total} 条如下："
    if intent == "trend":
        period_cn = _PERIOD_CN.get(result.get("period", "month"), "")
        return f"「{col}」的{period_cn}度趋势：最近一期 {result.get('latest')}，环比 {result.get('mom')}%"
    if intent == "group":
        return f"按「{result.get('group_by')}」分组统计「{col}」如下："
    if intent == "filter":
        return f"筛选出「{col}」{result.get('op_text')} {value} 的数据，共 {total} 条"
    return f"已分析问题：{question}"


_ALLOWED_OPS = {"max", "min", "mean", "sum", "top", "nunique", "count", "group", "filter", "stats"}


def _best_column(name: Any, cols: list[str]) -> str | None:
    """把模型给出的列引用归一化到真实列名：先精确匹配，再做子串到最近似。"""
    if name is None:
        return None
    s = str(name)
    exact = next((c for c in cols if c == s), None)
    if exact:
        return exact
    sub = next(
        (c for c in cols if s in c or c in s),
        None,
    )
    return sub


def _llm_query_plan(question: str, df: pd.DataFrame) -> dict | None:
    """配置了 LLM 时，让模型把自然语言问题解析成结构化查询计划（JSON）。

    返回带 op/column/n/group_by/condition 的 dict；未配置或解析失败返回 None（回退规则引擎）。
    """
    if not (settings.llm_api_key and settings.llm_model):
        return None
    import json as _json

    cols = list(map(str, df.columns))
    try:
        sample_txt = _json.dumps(df.head(2).to_dict(orient="records"), ensure_ascii=False, default=str)[:600]
    except Exception:  # noqa: BLE001
        sample_txt = ""
    prompt = (
        "你是数据分析助手。根据表格列名把用户问题解析成查询计划，只输出一个 JSON 对象，不要任何其他文字。\n"
        f"可用列（必须从这些列名中精确选择，不要自造列名）：{','.join(cols)}\n"
        f"示例数据（前2行）：{sample_txt}\n"
        "JSON 字段说明：\n"
        "- op: 必填，取值 max|min|mean|sum|top|nunique|count|group|filter|stats\n"
        "- column: 参与数值计算或排名的“数值列”名（op=group 时是聚合列，op=filter 时是被筛选列）\n"
        "- n: op=top 时返回条数（整数，如 3，对应“前三名”）\n"
        "- group_by: op=group 时的分组列名（非数值列）\n"
        "- condition_op: op=filter 时的比较符，取值 >|>=|<|<=|==\n"
        "- condition_value: op=filter 时的阈值（数字）\n"
        "判断要点：问“最大值/最高”用 max，“最低”用 min，“平均”用 mean，“总和”用 sum，"
        "“前N名/排名前N/最大前三”用 top 且 n=数字，“有多少/几行”用 count，"
        "“按某列分组/每X的Y”用 group，“大于/小于某值”用 filter。\n"
        f"用户问题：{question}\n"
        '输出示例：{"op":"top","column":"综合值","n":3}'
    )
    try:
        from langchain_openai import ChatOpenAI

        llm = ChatOpenAI(
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url or None,
            temperature=0,
        )
        raw = llm.invoke(prompt).content.strip()
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end == -1:
            return None
        data = _json.loads(raw[start : end + 1])
        if not isinstance(data, dict) or data.get("op") not in _ALLOWED_OPS:
            return None
        data["column"] = _best_column(data.get("column"), cols)
        data["group_by"] = _best_column(data.get("group_by"), cols)
        if data.get("n") is not None:
            data["n"] = int(data["n"])
        if data.get("condition_value") is not None:
            data["condition_value"] = float(data["condition_value"])
        return data
    except Exception as exc:  # noqa: BLE001 - LLM 解析失败时回退规则引擎
        import logging

        logging.getLogger(__name__).info("LLM 查询解析失败，回退规则引擎：%s", exc)
        return None


def nl_query(path: Path, sheet: str | None = None, question: str = "") -> dict:
    """自然语言查询：中文问题 → 规则意图识别 → Pandas 计算 → 返回文本 + 表格/图表。"""
    question = (question or "").strip()
    if not question:
        raise ExcelError("问题不能为空")
    df, resolved = _read_df(path, sheet)
    if df.empty:
        raise ExcelError("当前 Sheet 没有数据")

    intent = _extract_intent(question)
    mentioned = _mentioned_columns(question, df)
    numeric_cols = _numeric_columns(df)
    time_cols = _time_columns(df)

    # LLM 优先理解问题（配置了模型时），否则/失败时用规则识别
    plan = _llm_query_plan(question, df)
    if plan and plan.get("op"):
        intent = plan["op"]
    plan_col = plan.get("column") if plan else None
    plan_n = int(plan["n"]) if (plan and plan.get("n")) else 0

    # 值列：优先用 LLM 指明的数值列，否则取问题提及的数值列，再否则第一个数值列
    value_col = None
    if plan_col and plan_col in numeric_cols:
        value_col = plan_col
    if value_col is None:
        value_col = next((c for c in mentioned if c in numeric_cols), None) or (
            numeric_cols[0] if numeric_cols else None
        )
    # 分组列：优先用 LLM 指明的分组列，否则取问题提及的非数值列
    group_col = None
    if plan and plan.get("group_by") in df.columns and plan["group_by"] not in numeric_cols:
        group_col = plan["group_by"]
    if group_col is None:
        group_col = next((c for c in mentioned if c not in numeric_cols), None)
    if group_col is None and plan_col and plan_col in df.columns and plan_col not in numeric_cols:
        group_col = plan_col

    result: dict[str, Any] = {"intent": intent or "stats", "question": question, "sheet": resolved}
    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    chart: dict[str, Any] | None = None

    try:
        if intent == "trend" and value_col and time_cols:
            # 复用趋势分析（自动选时间列），返回精简结果
            trend = trend_analysis(
                path, sheet, time_column=time_cols[0], value_columns=[value_col], period="month"
            )
            rows = trend["rows"]
            columns = list(trend["rows"][0].keys()) if trend["rows"] else []
            chart = trend["chart"]
            last = trend["summary"].get(value_col, {})
            result.update(
                {
                    "column": value_col,
                    "period": trend["period"],
                    "latest": last.get("latest"),
                    "mom": last.get("mom"),
                }
            )
            result["answer"] = _answer_text(intent, question, result)
            return _wrap_nl(result, columns, rows, chart)

        if intent == "group" and group_col and value_col:
            # 百分比字符串列需先转数值再分组聚合（否则 sum/mean 会对字符串报错）
            grouped = (
                pd.DataFrame({group_col: df[group_col], value_col: _to_numeric(df[value_col])})
                .groupby(group_col)[value_col]
                .agg(["sum", "mean", "count"])
                .reset_index()
            )
            grouped = grouped.sort_values("sum", ascending=False)
            columns = list(map(str, grouped.columns))
            rows = excel_service._records(grouped.head(20))
            chart = {
                "chart_type": "bar",
                "x_column": str(grouped.columns[0]),
                "x_data": [_to_json(v) for v in grouped[grouped.columns[0]].tolist()],
                "series": [{"name": "sum", "data": [_to_json(v) for v in grouped["sum"].tolist()]}],
            }
            result.update({"group_by": group_col, "column": value_col})
            result["answer"] = _answer_text("group", question, result)
            return _wrap_nl(result, columns, rows, chart)

        if intent == "top" and value_col:
            n: int = plan_n if plan_n else _extract_top_n(question)
            show_cols = list(
                dict.fromkeys(c for c in (mentioned + [value_col]) if c in df.columns)
            ) or [value_col]
            top = df.iloc[_to_numeric(df[value_col]).nlargest(n).index][show_cols]
            columns = list(map(str, top.columns))
            rows = excel_service._records(top)
            result.update({"column": value_col, "total": n, "sort_by": value_col})
            result["answer"] = _answer_text("top", question, result)
            return _wrap_nl(result, columns, rows, None)

        if intent == "filter" and value_col and plan and plan.get("condition_op") and plan.get("condition_value") is not None:
            cmp_name = {">": "gt", ">=": "ge", "<": "lt", "<=": "le", "==": "eq"}.get(plan["condition_op"])
            fnum = _to_numeric(df[value_col])
            if cmp_name:
                ffiltered = df[getattr(fnum, cmp_name)(plan["condition_value"]).fillna(False)]
                result.update(
                    {"column": value_col, "value": plan["condition_value"], "op_text": plan["condition_op"], "total": len(ffiltered)}
                )
                result["answer"] = f"筛选出「{value_col}」{plan['condition_op']} {plan['condition_value']} 的数据，共 {len(ffiltered)} 条"
                columns = list(map(str, ffiltered.columns))
                frows = excel_service._records(ffiltered.head(50))
                return _wrap_nl(result, columns, frows, None)

        if intent == "filter" and value_col:
            match = re.search(r"(大于|小于|等于|超过|低于|不低于|不超过)\s*([\d.]+)", question)
            if match:
                op_text, num = match.group(1), float(match.group(2))
                op_map = {
                    "大于": ">", "超过": ">",
                    "小于": "<", "低于": "<",
                    "等于": "==",
                    "不低于": ">=", "不超过": "<=",
                }
                ops = {
                    ">": lambda s, v: s > v,
                    "<": lambda s, v: s < v,
                    "==": lambda s, v: s == v,
                    ">=": lambda s, v: s >= v,
                    "<=": lambda s, v: s <= v,
                }
                numeric = _to_numeric(df[value_col])
                filtered = df[ops[op_map[op_text]](numeric, num).fillna(False)]
                # "多少条/多少行" 只需数量，不返回明细表格
                if re.search(r"多少条|多少行|几条", question):
                    result.update({"column": value_col, "value": num, "op_text": op_text, "total": len(filtered)})
                    result["answer"] = f"筛选出「{value_col}」{op_text} {num} 的数据，共 {len(filtered)} 条"
                    return _wrap_nl(result, [], [], None)
                columns = list(map(str, filtered.columns))
                rows = excel_service._records(filtered.head(50))
                result.update({"column": value_col, "value": num, "op_text": op_text, "total": len(filtered)})
                result["answer"] = _answer_text("filter", question, result)
                return _wrap_nl(result, columns, rows, None)

        # 单值统计类（max/min/mean/sum/count/nunique）与兜底
        if value_col:
            numeric = _to_numeric(df[value_col])
            if intent in ("max", "min", "mean", "sum"):
                agg_func = {"max": "max", "min": "min", "mean": "mean", "sum": "sum"}[intent]
                value = getattr(numeric, agg_func)()
                # 列本身是百分比时，回答带 % 单位
                if _is_pct_col(df[value_col]):
                    result["unit"] = "%"
                result.update({"column": value_col, "value": round(float(value), 4) if pd.notna(value) else None})
            elif intent == "nunique":
                # 去重计数优先用问题提及的列（不限数值列，如"产品类别有多少种"）
                nun_col = next((c for c in mentioned if c in df.columns), None) or value_col
                result.update({"column": nun_col, "value": int(df[nun_col].nunique(dropna=True))})
            elif intent == "count":
                result.update({"value": len(df), "column": value_col})
            else:
                # 兜底：返回整体统计概览
                result.update(
                    {
                        "column": value_col,
                        "value": round(float(numeric.mean()), 4) if numeric.notna().any() else None,
                        "intent": "stats",
                    }
                )
        else:
            result.update({"value": len(df), "intent": "count"})

        result["answer"] = _answer_text(result["intent"], question, result)
        return _wrap_nl(result, columns, rows, None)

    except ExcelError:
        raise
    except Exception as exc:  # noqa: BLE001 - 问题解析失败时给出友好提示
        raise ExcelError(f"无法理解问题，请尝试更明确的问法（如：销售额的最大值、各区域的销售额）：{exc}") from exc


def _wrap_nl(result: dict[str, Any], columns: list[str], rows: list[dict[str, Any]], chart: dict[str, Any] | None) -> dict:
    """组装 NL 查询统一返回结构。"""
    return {
        "sheet": result.pop("sheet", "") if "sheet" in result else "",
        "question": result.get("question"),
        "intent": result.get("intent"),
        "answer": result.get("answer"),
        "result": result,
        "columns": columns,
        "rows": rows,
        "chart": chart,
    }


def _llm_chat(prompt: str) -> str | None:
    """调用 LLM 生成/润色文本；未配置时返回 None（调用方走规则模板）。"""
    if not (settings.llm_api_key and settings.llm_model):
        return None
    try:
        from langchain_openai import ChatOpenAI

        llm = ChatOpenAI(
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url or None,
            temperature=0.3,
        )
        return llm.invoke(prompt).content
    except Exception as exc:  # noqa: BLE001 - LLM 故障不影响功能
        import logging

        logging.getLogger(__name__).warning("LLM 调用失败，降级为规则报告：%s", exc)
        return None


def _is_id_like_column(name: str) -> bool:
    """跳过订单号、编号等高基数字段，优先选区域/类别等分析维度。"""
    lowered = str(name).lower()
    if any(k in lowered for k in ("id", "编号", "单号", "uuid", "code")):
        return True
    if any(k in str(name) for k in ("订单", "流水", "序号")):
        return True
    return False


def _pick_categorical_columns(df: pd.DataFrame, numeric_cols: list[str]) -> list[str]:
    """选取适合分组汇总的类别列（唯一值适中、非 ID 类）。"""
    result: list[str] = []
    row_count = len(df)
    preferred = ("区域", "城市", "类别", "产品", "部门", "渠道", "品牌", "地区")
    candidates: list[tuple[int, str]] = []
    for col in df.columns:
        cname = str(col)
        if cname in numeric_cols:
            continue
        nunique = int(df[col].nunique(dropna=True))
        if nunique < 2 or nunique > min(30, max(5, row_count // 3)):
            continue
        if _is_id_like_column(cname):
            continue
        priority = 0
        for i, key in enumerate(preferred):
            if key in cname:
                priority = len(preferred) - i
                break
        candidates.append((priority, cname))
    candidates.sort(key=lambda x: (-x[0], x[1]))
    return [name for _, name in candidates[:4]]


def _pick_metric_columns(numeric_cols: list[str]) -> list[str]:
    """优先选取销售额、成本等业务指标列。"""
    preferred = ("销售额", "销售金额", "收入", "营收", "成本", "利润", "订单数", "客户数")
    ordered: list[str] = []
    for key in preferred:
        for col in numeric_cols:
            if key in str(col) and col not in ordered:
                ordered.append(col)
    for col in numeric_cols:
        if col not in ordered:
            ordered.append(col)
    return ordered[:4]


def generate_insight(path: Path, sheet: str | None = None) -> dict:
    """生成 AI 洞察报告。

    流程：Pandas 计算事实（统计/TopN/趋势）→ 规则模板拼装中文报告；
    若配置了 LLM，则将「事实」交给 LLM 润色成更自然的报告（LLM 只解释，不计算）。
    """
    df, resolved = _read_df(path, sheet)
    if df.empty:
        raise ExcelError("当前 Sheet 没有数据")

    stats = excel_service.compute_stats(path, resolved)
    numeric_cols = _numeric_columns(df)
    time_cols = _time_columns(df)

    facts: dict[str, Any] = {"row_count": len(df), "col_count": len(df.columns)}
    facts["missing_rate"] = stats["missing_rate"]

    metric_cols = _pick_metric_columns(numeric_cols)

    # 关键数值列统计（含合计，便于汇报）
    col_summary: dict[str, dict[str, Any]] = {}
    for col in metric_cols[:5]:
        numeric = pd.to_numeric(df[col], errors="coerce").dropna()
        if len(numeric):
            col_summary[str(col)] = {
                "sum": round(float(numeric.sum()), 2),
                "mean": round(float(numeric.mean()), 2),
                "max": round(float(numeric.max()), 2),
                "min": round(float(numeric.min()), 2),
            }
    facts["columns"] = col_summary

    # 类别维度 Top 分布（跳过订单号等高基数字段）
    cat_cols = _pick_categorical_columns(df, numeric_cols)
    dim_summaries: dict[str, dict[str, Any]] = {}
    for cat_col in cat_cols[:3]:
        vc = df[cat_col].value_counts().head(5)
        dim_summaries[cat_col] = {str(k): int(v) for k, v in vc.items()}
    if dim_summaries:
        facts["dimensions"] = dim_summaries
        first_dim = next(iter(dim_summaries))
        facts["top_values"] = dim_summaries[first_dim]
        facts["top_column"] = first_dim

    # 按维度汇总核心指标（如各区域销售额）
    group_summaries: dict[str, dict[str, float]] = {}
    primary_metric = metric_cols[0] if metric_cols else None
    if primary_metric and cat_cols:
        metric_series = pd.to_numeric(df[primary_metric], errors="coerce")
        for cat_col in cat_cols[:2]:
            grouped = (
                df.assign(_metric=metric_series)
                .groupby(cat_col, dropna=True)["_metric"]
                .sum()
                .sort_values(ascending=False)
                .head(5)
            )
            if grouped.notna().any():
                group_summaries[str(cat_col)] = {
                    str(k): round(float(v), 2) for k, v in grouped.items() if pd.notna(v)
                }
    if group_summaries:
        facts["group_summaries"] = group_summaries

    # 趋势摘要（若有时间列）
    if time_cols:
        try:
            trend = trend_analysis(path, resolved, time_column=time_cols[0], period="month")
            last = trend["summary"]
            if last:
                col = trend["value_columns"][0]
                facts["trend"] = {
                    "column": col,
                    "latest": last[col]["latest"],
                    "mom": last[col]["mom"],
                    "period": trend["period"],
                }
        except Exception:  # noqa: BLE001 - 趋势异常不影响报告主体
            pass

    # 规则模板生成报告
    sections: list[str] = []
    sections.append(
        f"本次分析的数据共 {facts['row_count']} 行、{facts['col_count']} 列，"
        f"整体空值率约 {round(facts['missing_rate'] * 100, 2)}%。"
    )
    if facts["columns"]:
        for col, s in list(facts["columns"].items())[:4]:
            sections.append(
                f"关键指标「{col}」：合计 {s['sum']:,.2f}，均值 {s['mean']:,.2f}，"
                f"范围 {s['min']:,.2f} ~ {s['max']:,.2f}。"
            )
    if facts.get("group_summaries") and primary_metric:
        for dim, grouped in list(facts["group_summaries"].items())[:2]:
            tops = "、".join(f"{k} {v:,.2f}" for k, v in list(grouped.items())[:5])
            sections.append(f"按「{dim}」汇总「{primary_metric}」Top：{tops}。")
    elif facts.get("top_values"):
        tops = "、".join(f"{k}（{v} 条）" for k, v in list(facts["top_values"].items())[:5])
        sections.append(f"「{facts['top_column']}」维度记录数 Top：{tops}。")
    if facts.get("trend"):
        t = facts["trend"]
        direction = "上升" if t["mom"] and t["mom"] > 0 else "下降"
        sections.append(
            f"时间维度上，「{t['column']}」最近一期为 {t['latest']}，"
            f"较上一期{direction} {abs(t['mom'])}%（环比）。"
        )
    if facts["missing_rate"] > 0.05:
        sections.append("注意：数据存在一定比例的空值，建议在分析前进行缺失值处理。")
    if not facts["columns"]:
        sections.append("当前 Sheet 未识别到有效的数值列，建议选择包含数值数据的 Sheet 进行分析。")

    # LLM 润色（可选）
    report_text = "\n".join(sections)
    if settings.llm_api_key and settings.llm_model:
        prompt = (
            "你是一名数据分析师。请基于以下事实数据，生成一份简洁专业的 Excel 数据分析洞察报告"
            "（2~4 段，不要编造事实，只做解释与归纳）：\n"
            f"{report_text}\n---\n事实数据：{facts}"
        )
        llm_report = _llm_chat(prompt)
        if llm_report:
            report_text = llm_report

    return {
        "sheet": resolved,
        "report": report_text,
        "sections": sections,
        "llm_generated": bool(settings.llm_api_key and settings.llm_model),
        "facts": facts,
    }
