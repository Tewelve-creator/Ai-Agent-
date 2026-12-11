"""Excel Agent API 路由（王瑞负责）。

接口清单（前缀 /api/v1/excel）：
- POST /upload    上传 Excel 文件（存 MinIO），返回 file_id 与 Sheet 列表
- POST /generate  按自然语言需求 AI 生成 Excel
- GET  /download  下载已生成/已上传文件
- GET  /sheets    获取 Sheet 列表
- GET  /preview   分页预览表格数据（支持排序）
- GET  /stats     基础统计指标
- GET  /chart     图表数据（ECharts 格式）
- POST /agent     统一 Agent 入口（返回 TaskResult）

统一返回格式：{"code": 0, "message": "ok", "data": {...}}
"""
from pathlib import Path
from typing import Any
from uuid import uuid4

import io

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_owner_id, require_perm
from app.core.rate_limit import check_rate_limit
from app.db.session import get_db

from app.agents.excel_agent import run_excel_task
from app.services import excel_service
from app.services.excel_service import inspect_excel
from app.services.minio_storage import load_file, save_file
from app.services.file_registry import register_file, require_file_owner

router = APIRouter(dependencies=[Depends(require_perm("agent:excel"))])

MAX_FILE_SIZE = 50 * 1024 * 1024  # 单文件上限 50MB


class GenerateExcelBody(BaseModel):
    prompt: str = Field(..., min_length=4, max_length=2000)
    rows: int = Field(default=8, ge=1, le=50)
    with_sample_data: bool = True


def _path_for(file_id: str) -> Path:
    """按 file_id 获取本地缓存文件路径，找不到时返回 404。"""
    try:
        return load_file(file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/upload")
async def upload(
    file: UploadFile = File(...),
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    check_rate_limit(owner_id, "excel:upload")
    """接收 Excel 文件：先落本地缓存，再写入 MinIO。"""
    filename = file.filename or "upload.xlsx"
    suffix = Path(filename).suffix.lower()
    if suffix not in excel_service.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型 {suffix}，仅支持 {sorted(excel_service.ALLOWED_EXTENSIONS)}",
        )

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件内容为空")
    if len(data) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="文件大小超过 50MB 限制")

    meta = save_file(data, filename)
    await register_file(
        db,
        file_id=meta["file_id"],
        owner_id=owner_id,
        filename=filename,
        size=len(data),
        object_key=meta["object_name"],
        content_type=file.content_type or "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        content=data,
    )
    try:
        path = _path_for(meta["file_id"])
        sheet_names = excel_service.get_sheet_names(path)
        active_sheet = sheet_names[0] if sheet_names else None
    except excel_service.ExcelError as exc:
        raise HTTPException(status_code=400, detail=f"文件解析失败: {exc}") from exc

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "file_id": meta["file_id"],
            "filename": filename,
            "size": len(data),
            "stored": meta["stored"],
            "sheet_names": sheet_names,
            "active_sheet": active_sheet,
        },
    }


@router.post("/generate")
async def generate_excel(
    body: GenerateExcelBody,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """根据自然语言需求 AI 生成 Excel，并写入存储（可直接进入后续分析）。"""
    check_rate_limit(owner_id, "excel:generate")
    try:
        data = excel_service.generate_workbook_from_prompt(
            body.prompt,
            rows=body.rows,
            with_sample_data=body.with_sample_data,
        )
        path = _path_for(data["file_id"])
        content = path.read_bytes()
        await register_file(
            db,
            file_id=data["file_id"],
            owner_id=owner_id,
            filename=data["filename"],
            size=len(content),
            object_key=f"excel/{path.name}",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            content=content,
        )
    except excel_service.ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"生成失败: {exc}") from exc
    return {"code": 0, "message": "ok", "data": data}


@router.get("/download")
async def download_excel(file_id: str, owner_id: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """下载已上传/已生成的 Excel 文件。"""
    try:
        await require_file_owner(db, file_id, owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail="文件不存在") from exc
    path = _path_for(file_id)
    return FileResponse(
        path,
        filename=path.name if path.suffix else f"{file_id}.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.get("/sheets")
async def sheets(file_id: str, sheet: str | None = None, owner_id: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """返回工作簿全部 Sheet 名称。"""
    try:
        await require_file_owner(db, file_id, owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail="文件不存在") from exc
    path = _path_for(file_id)
    try:
        sheet_names = excel_service.get_sheet_names(path)
        active_sheet = sheet or (sheet_names[0] if sheet_names else None)
    except excel_service.ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "code": 0,
        "message": "ok",
        "data": {"file_id": file_id, "sheet_names": sheet_names, "active_sheet": active_sheet},
    }


@router.get("/preview")
async def preview(
    file_id: str,
    sheet: str | None = None,
    page: int = 1,
    page_size: int = 50,
    sort_by: str | None = None,
    sort_order: str = "asc",
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """分页返回指定 Sheet 的表格数据，支持单列排序。"""
    try:
        await require_file_owner(db, file_id, owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail="文件不存在") from exc
    path = _path_for(file_id)
    try:
        data = excel_service.preview_sheet(path, sheet, page, page_size, sort_by, sort_order)
    except excel_service.ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": 0, "message": "ok", "data": data}


@router.get("/stats")
async def stats(file_id: str, sheet: str | None = None, owner_id: str = Depends(get_owner_id), db: AsyncSession = Depends(get_db)):
    """返回整体与逐列统计指标。"""
    try:
        await require_file_owner(db, file_id, owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail="文件不存在") from exc
    path = _path_for(file_id)
    try:
        data = excel_service.compute_stats(path, sheet)
    except excel_service.ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": 0, "message": "ok", "data": data}


@router.get("/chart")
async def chart(
    file_id: str,
    sheet: str | None = None,
    chart_type: str = "bar",
    x_column: str | None = None,
    y_columns: str | None = None,
    limit: int = 50,
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    """返回 ECharts 格式图表数据（bar / line）。y_columns 为逗号分隔的多列。"""
    try:
        await require_file_owner(db, file_id, owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail="文件不存在") from exc
    path = _path_for(file_id)
    y_list = [c.strip() for c in (y_columns or "").split(",") if c.strip()]
    try:
        data = excel_service.build_chart_data(
            path, sheet, chart_type, x_column, y_list, limit
        )
    except excel_service.ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": 0, "message": "ok", "data": data}


@router.post("/agent")
async def agent(
    payload: dict[str, Any],
    owner_id: str = Depends(get_owner_id),
    db: AsyncSession = Depends(get_db),
):
    check_rate_limit(owner_id, "excel:agent")
    """统一 Agent 入口：按 action + params 执行任务，返回 TaskResult。"""
    params = payload.get("params") or {}
    file_id = str(params.get("file_id") or "").strip()
    if file_id:
        try:
            await require_file_owner(db, file_id, owner_id)
        except PermissionError as exc:
            raise HTTPException(status_code=404, detail="文件不存在") from exc
    task_id = payload.get("task_id") or f"task_{uuid4().hex[:10]}"
    result = run_excel_task(
        task_id=task_id,
        action=str(payload.get("action", "")),
        params=params,
    )
    generated_id = str((result.output or {}).get("file_id") or "").strip()
    if generated_id and not file_id:
        path = _path_for(generated_id)
        content = path.read_bytes()
        await register_file(
            db,
            file_id=generated_id,
            owner_id=owner_id,
            filename=str((result.output or {}).get("filename") or path.name),
            size=len(content),
            object_key=f"excel/{path.name}",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            content=content,
        )
    return result


@router.post("/inspect")
async def inspect(
    file: UploadFile = File(...),
    owner_id: str = Depends(get_owner_id),
):
    """内存解析 Excel 结构，供办公助手 ExcelTool 跨模块调用。"""
    check_rate_limit(owner_id, "excel:inspect")
    safe_name = Path(file.filename or "upload.xlsx").name
    ext = Path(safe_name).suffix.lower()
    if ext not in excel_service.ALLOWED_EXTENSIONS and ext != ".xls":
        raise HTTPException(
            status_code=400,
            detail=f"不支持的扩展名 {ext or '无扩展名'}，仅支持 {sorted(excel_service.ALLOWED_EXTENSIONS)}",
        )
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件内容为空")
    if len(data) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="文件大小超过 50MB 限制")
    try:
        result = inspect_excel(io.BytesIO(data))
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Excel 解析失败: {exc}") from exc
    return {"code": 0, "message": "ok", "data": result}

