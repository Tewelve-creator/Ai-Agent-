"""数据分析 API 路由（王瑞负责，第二阶段 AI 能力）。

接口清单（前缀 /api/v1/data）：
- GET  /               模块信息
- POST /clean          数据清洗（缺失值处理 + 异常值检测）
- POST /trend          趋势分析（周期聚合 + 环比 + 同比）
- POST /nl-query       自然语言查询（中文问题 → 意图识别 → Pandas 计算）
- POST /insight        AI 洞察报告（规则模板打底，配置 LLM 后自动润色）

统一返回格式：{"code": 0, "message": "ok", "data": {...}}
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_owner_id, require_perm
from app.db.session import get_db

from app.services import data_service
from app.services.excel_service import ExcelError
from app.services.minio_storage import load_file
from app.services.file_registry import require_file_owner

router = APIRouter(dependencies=[Depends(require_perm("agent:data"))])


def _path_for(file_id: str):
    """按 file_id 获取文件路径，找不到返回 404。"""
    try:
        return load_file(file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _run(fn, *args, **kwargs):
    """统一执行数据分析计算，业务异常转 HTTP 400。"""
    try:
        return fn(*args, **kwargs)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _owned_path(db: AsyncSession, file_id: str, owner_id: str):
    try:
        await require_file_owner(db, file_id, owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail="文件不存在") from exc
    return _path_for(file_id)


@router.get("")
async def index(owner_id: str = Depends(get_owner_id)):
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "module": "数据分析",
            "owner": "王瑞",
            "features": ["数据清洗", "趋势分析", "自然语言查询", "AI 洞察报告"],
            "requester": owner_id,
        },
    }


@router.post("/clean")
async def clean(payload: dict[str, Any], owner_id: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """数据清洗：缺失值处理 + 异常值检测（只读分析，不写回原文件）。"""
    file_id = payload.get("file_id")
    if not file_id:
        raise HTTPException(status_code=400, detail="缺少参数 file_id")
    path = await _owned_path(db, str(file_id), owner_id)
    data = _run(
        data_service.clean_data,
        path,
        payload.get("sheet"),
        missing_strategy=payload.get("missing_strategy", "none"),
        missing_columns=payload.get("missing_columns"),
        fill_value=payload.get("fill_value"),
        outlier_strategy=payload.get("outlier_strategy", "none"),
        outlier_columns=payload.get("outlier_columns"),
        outlier_threshold=float(payload.get("outlier_threshold", 3.0)),
        limit=int(payload.get("limit", 100)),
    )
    return {"code": 0, "message": "ok", "data": data}


@router.post("/trend")
async def trend(payload: dict[str, Any], owner_id: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """趋势分析：按周期聚合 + 环比 + 同比。"""
    file_id = payload.get("file_id")
    if not file_id:
        raise HTTPException(status_code=400, detail="缺少参数 file_id")
    path = await _owned_path(db, str(file_id), owner_id)
    data = _run(
        data_service.trend_analysis,
        path,
        payload.get("sheet"),
        time_column=payload.get("time_column"),
        value_columns=payload.get("value_columns"),
        period=payload.get("period", "month"),
        agg=payload.get("agg", "sum"),
    )
    return {"code": 0, "message": "ok", "data": data}


@router.post("/nl-query")
async def nl_query(payload: dict[str, Any], owner_id: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """自然语言查询：中文问题 → 意图识别 → Pandas 计算 → 文本 + 表格/图表。"""
    file_id = payload.get("file_id")
    question = payload.get("question", "").strip()
    if not file_id:
        raise HTTPException(status_code=400, detail="缺少参数 file_id")
    if not question:
        raise HTTPException(status_code=400, detail="缺少参数 question")
    path = await _owned_path(db, str(file_id), owner_id)
    data = _run(data_service.nl_query, path, payload.get("sheet"), question)
    return {"code": 0, "message": "ok", "data": data}


@router.post("/insight")
async def insight(payload: dict[str, Any], owner_id: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """生成 AI 洞察报告（LLM 未配置时使用规则模板，保证可用）。"""
    file_id = payload.get("file_id")
    if not file_id:
        raise HTTPException(status_code=400, detail="缺少参数 file_id")
    path = await _owned_path(db, str(file_id), owner_id)
    data = _run(data_service.generate_insight, path, payload.get("sheet"))
    return {"code": 0, "message": "ok", "data": data}
