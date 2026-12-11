from datetime import datetime
from io import BytesIO
from pathlib import Path
import os
import shutil
import sqlite3
import subprocess

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from starlette.responses import FileResponse, JSONResponse, Response

from app.core.auth import require_perm
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models.assistant import Task
from app.models.calendar import CalendarEvent
from app.models.email import Email
from app.models.oa import OAFlow
from app.models.rag import Document, KnowledgeBase

router = APIRouter()


def _database_engine() -> str:
    """从配置中识别当前数据源，避免把 SQLite 工具用于 PostgreSQL。"""
    database_url = (get_settings().database_url or "").lower()
    if database_url.startswith("postgresql"):
        return "postgresql"
    if database_url.startswith("sqlite"):
        return "sqlite"
    return "unknown"


def _excel_value(value):
    """Excel 单元格只接收基础类型；None 用空白表示。"""
    if value is None:
        return ""
    if isinstance(value, datetime):
        # PostgreSQL 的 timestamptz 会带时区，openpyxl 不接受该类型。
        return value.astimezone().replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _readable_workbook_bytes(sheets: list[tuple[str, list[str], list[list[object]]]]) -> bytes:
    """生成直接可打开的业务数据工作簿，不包含系统密钥或原始附件。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    workbook = Workbook()
    workbook.remove(workbook.active)
    header_fill = PatternFill("solid", fgColor="1D4ED8")
    header_font = Font(color="FFFFFF", bold=True)
    for sheet_name, headers, rows in sheets:
        sheet = workbook.create_sheet(sheet_name[:31])
        sheet.append(headers)
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for row in rows:
            sheet.append([_excel_value(value) for value in row])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for column in sheet.columns:
            letter = column[0].column_letter
            width = max((len(str(cell.value or "")) for cell in column), default=10)
            sheet.column_dimensions[letter].width = min(max(width + 2, 10), 36)
            for cell in column:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        sheet.row_dimensions[1].height = 22
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@router.get("/health")
@router.get("/health/ready")
async def readiness(request: Request):
    checks = {"application": getattr(request.app.state, "startup_status", "unknown")}
    settings = get_settings()
    try:
        async with get_session_factory()() as session:
            await session.execute(text("SELECT 1"))
            dialect = session.bind.dialect.name if session.bind is not None else "unknown"
            checks["database_engine"] = dialect
            try:
                version = (await session.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))).scalar_one_or_none()
                checks["schema_migration"] = f"tracked:{version}" if version else "not_initialized"
            except Exception:
                checks["schema_migration"] = "not_initialized"
        checks["database"] = "ready"
    except Exception as exc:  # pragma: no cover - depends on runtime infrastructure
        checks["database"] = "unavailable"
        request.app.state.startup_status = "degraded"
        request.app.state.startup_error = type(exc).__name__

    # 下列依赖均为可选能力：未配置时明确告知，而不是误报为服务故障。
    checks["redis"] = "configured" if settings.redis_url else "not_configured"
    checks["object_storage"] = "configured" if settings.minio_access_key and settings.minio_secret_key else "not_configured"
    checks["model_service"] = "configured" if settings.llm_model and settings.llm_api_key else "not_configured"

    ready = checks["application"] == "ready" and checks["database"] == "ready"
    data = {
        "status": "healthy" if ready else "degraded",
        "ready": ready,
        "checks": checks,
    }
    if not ready:
        data["error_type"] = getattr(request.app.state, "startup_error", None)
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"code": 0 if ready else 50300, "message": "ok" if ready else "service not ready", "data": data},
    )


@router.get("/health/live")
async def liveness():
    """仅表示 Web 进程可响应，不代表依赖服务已经就绪。"""
    return {"code": 0, "message": "ok", "data": {"status": "alive"}}


@router.get("/health/backup")
async def download_local_backup(_: str = Depends(require_perm("system:settings"))):
    """按当前数据库引擎导出备份；网页端只允许恢复 SQLite 开发快照。"""
    engine = _database_engine()
    if engine == "postgresql":
        database_url = make_url(get_settings().database_url)
        if not database_url.username or not database_url.database:
            raise HTTPException(status_code=503, detail="PostgreSQL 连接配置不完整，无法导出备份")
        try:
            result = subprocess.run(
                [
                    "docker", "exec", "ai-agent-postgres", "pg_dump",
                    "-U", database_url.username,
                    "-d", database_url.database,
                    "-Fc",
                ],
                capture_output=True,
                check=False,
                timeout=90,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail="未找到 Docker 命令，无法导出 PostgreSQL 备份") from exc
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="PostgreSQL 备份超时，请确认数据库服务正常后重试") from exc
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip() or "未知错误"
            raise HTTPException(status_code=503, detail=f"PostgreSQL 备份失败：{detail[:180]}")
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return Response(
            content=result.stdout,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="aioffice-postgresql-{timestamp}.dump"'},
        )
    if engine != "sqlite":
        raise HTTPException(
            status_code=409,
            detail="当前数据库类型无法识别，暂不提供备份下载。",
        )
    source = Path(__file__).resolve().parents[4] / "email_dev.db"
    if not source.exists():
        raise HTTPException(status_code=404, detail="本地备份文件不存在")
    return FileResponse(source, media_type="application/octet-stream", filename="aioffice-local-backup.db")


@router.get("/health/export/readable")
async def download_readable_export(_: str = Depends(require_perm("system:settings"))):
    """导出可直接用 Excel 查看的业务摘要，限拥有系统设置权限的角色使用。"""
    async with get_session_factory()() as session:
        tasks = (await session.execute(select(Task).order_by(Task.created_at.desc()))).scalars().all()
        emails = (await session.execute(select(Email).order_by(Email.received_at.desc()))).scalars().all()
        events = (await session.execute(select(CalendarEvent).order_by(CalendarEvent.start_at.desc()))).scalars().all()
        flows = (await session.execute(select(OAFlow).order_by(OAFlow.submitted_at.desc()))).scalars().all()
        knowledge_bases = (await session.execute(select(KnowledgeBase).order_by(KnowledgeBase.created_at.desc()))).scalars().all()
        documents = (await session.execute(select(Document).order_by(Document.created_at.desc()))).scalars().all()

    exported_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sheets = [
        (
            "汇总",
            ["项目", "数量", "说明"],
            [
                ["导出时间", exported_at, "管理员业务数据摘要"],
                ["助手任务", len(tasks), "不包含对话正文"],
                ["邮件", len(emails), "不包含邮件正文和附件内容"],
                ["日程", len(events), "日程基础信息"],
                ["OA 审批", len(flows), "不包含表单详情和附件"],
                ["知识库", len(knowledge_bases), "知识库基础信息"],
                ["知识文档", len(documents), "不包含原始文档内容"],
            ],
        ),
        (
            "助手任务",
            ["任务 ID", "任务内容", "团队", "负责人", "截止时间", "是否完成", "创建时间"],
            [[item.id, item.text, item.team, item.owner, item.due, "是" if item.done else "否", item.created_at] for item in tasks],
        ),
        (
            "邮件",
            ["邮件 ID", "主题", "发件人", "收件人", "文件夹", "状态", "分类", "是否星标", "来源", "接收时间"],
            [[item.id, item.subject, item.sender, item.recipients, item.folder, item.status, item.category, "是" if item.is_starred else "否", item.source, item.received_at] for item in emails],
        ),
        (
            "日程",
            ["日程 ID", "标题", "开始时间", "结束时间", "地点", "类型", "参与人", "来源", "创建时间"],
            [[item.id, item.title, item.start_at, item.end_at, item.location, item.event_type, item.participants, item.source, item.created_at] for item in events],
        ),
        (
            "OA 审批",
            ["流程编号", "标题", "类型", "申请人", "部门", "状态", "当前节点", "提交时间", "更新时间"],
            [[item.flow_no, item.title, item.flow_type, item.applicant, item.department, item.status, item.current_node, item.submitted_at, item.updated_at] for item in flows],
        ),
        (
            "知识库",
            ["知识库 ID", "名称", "分类", "描述", "创建时间", "更新时间"],
            [[item.id, item.name, item.category, item.description, item.created_at, item.updated_at] for item in knowledge_bases],
        ),
        (
            "知识文档",
            ["文档 ID", "所属知识库", "文件名", "类型", "状态", "版本", "分块数", "创建时间"],
            [[item.id, item.knowledge_base_id, item.filename, item.mime_type, item.status, item.version, item.chunk_count, item.created_at] for item in documents],
        ),
    ]
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return Response(
        content=_readable_workbook_bytes(sheets),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="aioffice-readable-data-{timestamp}.xlsx"'},
    )


@router.post("/health/backup/restore")
async def restore_local_backup(
    file: UploadFile = File(...),
    confirm: bool = False,
    _: str = Depends(require_perm("system:settings")),
):
    """恢复开发环境 SQLite 快照。生产环境只允许使用平台级数据库恢复流程。"""
    settings = get_settings()
    if _database_engine() != "sqlite":
        raise HTTPException(
            status_code=409,
            detail="当前使用 PostgreSQL，禁止导入 SQLite 文件，以免误以为已恢复当前业务数据。",
        )
    if (settings.app_env or "development").lower() not in {"development", "dev", "local"}:
        raise HTTPException(status_code=409, detail="生产环境禁止通过 Web 恢复数据库，请使用平台维护流程")
    if not confirm:
        raise HTTPException(status_code=400, detail="恢复会覆盖当前本地数据，请勾选确认后再提交")
    if not (file.filename or "").lower().endswith((".db", ".sqlite", ".sqlite3")):
        raise HTTPException(status_code=400, detail="请选择 SQLite 数据库备份文件（.db / .sqlite）")

    raw = await file.read()
    if len(raw) < 100 or not raw.startswith(b"SQLite format 3\\x00"):
        raise HTTPException(status_code=400, detail="备份文件不是有效的 SQLite 数据库")

    base = Path(__file__).resolve().parents[4]
    target = base / "email_dev.db"
    staging = base / "storage" / "restore-upload.sqlite"
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_bytes(raw)
    try:
        connection = sqlite3.connect(staging)
        connection.execute("PRAGMA schema_version").fetchone()
        connection.close()
    except sqlite3.DatabaseError as exc:
        staging.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="备份文件校验失败，无法读取 SQLite 结构") from exc

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safety_copy = base / "storage" / f"email_dev.before-restore-{timestamp}.db"
    if target.exists():
        shutil.copy2(target, safety_copy)
    os.replace(staging, target)
    return {
        "code": 0,
        "message": "恢复完成",
        "data": {"restored": True, "safety_backup": safety_copy.name if safety_copy.exists() else None},
    }
