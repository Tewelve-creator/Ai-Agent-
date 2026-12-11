"""
邮件 Agent API

分层：Router -> EmailService / email_agent -> Model
统一响应：普通 CRUD 用 ApiResponse；AI 能力用 TaskResult。
"""

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import email_agent
from app.core.auth import get_owner_id
from app.db.session import get_db
from app.schemas.common import ApiResponse, TaskResult
from app.schemas.email import EmailCreate, EmailDetail, EmailImportData, EmailListData, EmailUpdate
from app.services.email_service import EmailService

router = APIRouter()


@router.get("", response_model=ApiResponse[EmailListData], summary="分页邮件列表")
async def list_emails(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    folder: str | None = Query("inbox", description="inbox/starred/sent/drafts/trash/spam/archived"),
    status: str | None = Query(None, description="unread / read / archived"),
    keyword: str | None = Query(None, description="搜索主题/发件人/正文"),
    category: str | None = Query(None, description="标签分类"),
    source: str | None = Query("all", description="all=全部 / demo=种子 / upload=.eml导入"),
    account_email: str | None = Query(None, description="当前登录邮箱，用于隔离收件箱"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    data = await EmailService(db, owner_id).list_emails(
        page=page,
        page_size=page_size,
        folder=folder,
        status=status,
        keyword=keyword,
        category=category,
        source=source,
        account_email=account_email,
    )
    return ApiResponse(data=data)


@router.get("/{email_id}", response_model=ApiResponse[EmailDetail], summary="邮件详情")
async def get_email(email_id: int, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    data = await EmailService(db, owner_id).get_email(email_id)
    if not data:
        raise HTTPException(status_code=404, detail="邮件不存在")
    return ApiResponse(data=data)


@router.post("", response_model=ApiResponse[EmailDetail], summary="新增邮件")
async def create_email(payload: EmailCreate, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    data = await EmailService(db, owner_id).create_email(payload)
    return ApiResponse(message="created", data=data)


@router.post("/import-eml", response_model=ApiResponse[EmailImportData], summary="上传并解析本地 .eml 邮件")
async def import_eml(
    files: list[UploadFile] = File(..., description="一个或多个 .eml 文件"),
    account_email: str | None = Query(None, description="导入到哪个登录邮箱"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    if not files:
        raise HTTPException(status_code=400, detail="请选择 .eml 文件")
    payload: list[tuple[str, bytes]] = []
    for item in files:
        raw = await item.read()
        payload.append((item.filename or "mail.eml", raw))
    imported, failed = await EmailService(db, owner_id).import_eml_files(payload, mailbox=account_email)
    return ApiResponse(
        message=f"成功导入 {len(imported)} 封" + (f"，失败 {len(failed)} 封" if failed else ""),
        data=EmailImportData(imported=imported, failed=failed),
    )


@router.patch("/{email_id}", response_model=ApiResponse[EmailDetail], summary="更新邮件状态")
async def update_email(email_id: int, payload: EmailUpdate, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    data = await EmailService(db, owner_id).update_email(email_id, payload)
    if not data:
        raise HTTPException(status_code=404, detail="邮件不存在")
    return ApiResponse(message="updated", data=data)


@router.delete("/{email_id}", response_model=ApiResponse[dict], summary="删除邮件（默认软删除到 trash）")
async def delete_email(
    email_id: int,
    hard: bool = Query(False, description="是否物理删除"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    ok = await EmailService(db, owner_id).delete_email(email_id, hard=hard)
    if not ok:
        raise HTTPException(status_code=404, detail="邮件不存在")
    return ApiResponse(message="deleted", data={"id": email_id, "hard": hard})


@router.get(
    "/{email_id}/attachments/{index}/download",
    summary="下载附件（MinIO / 本地回退）",
)
async def download_attachment(email_id: int, index: int, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    result = await EmailService(db, owner_id).get_attachment(email_id, index)
    if not result:
        raise HTTPException(status_code=404, detail="附件不存在")
    filename, content = result
    encoded = quote(filename)
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
        },
    )


# ---------------------------------------------------------------------------
# 二期 AI 能力
# ---------------------------------------------------------------------------


@router.post("/{email_id}/summarize", response_model=TaskResult, summary="邮件摘要")
async def summarize_email(email_id: int, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    email = await EmailService(db, owner_id).get_email(email_id)
    if not email:
        raise HTTPException(status_code=404, detail="邮件不存在")
    return await email_agent.summarize_email(
        subject=email.subject, sender=email.sender, body=email.body
    )


@router.post("/{email_id}/classify", response_model=TaskResult, summary="邮件智能分类")
async def classify_email(
    email_id: int,
    persist: bool = Query(True, description="是否写回 category"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    svc = EmailService(db, owner_id)
    email = await svc.get_email(email_id)
    if not email:
        raise HTTPException(status_code=404, detail="邮件不存在")
    result = await email_agent.classify_email(subject=email.subject, body=email.body)
    category = (result.output or {}).get("category")
    if persist and category:
        updated = await svc.update_email(email_id, EmailUpdate(category=str(category)))
        if updated:
            result.output["persisted"] = True
            result.output["email"] = updated.model_dump(mode="json")
    return result


@router.post("/{email_id}/extract", response_model=TaskResult, summary="关键信息 / 任务提取")
async def extract_email(email_id: int, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    email = await EmailService(db, owner_id).get_email(email_id)
    if not email:
        raise HTTPException(status_code=404, detail="邮件不存在")
    attachments = [a.name for a in (email.attachment_meta or [])]
    return await email_agent.extract_email(
        subject=email.subject,
        sender=email.sender,
        body=email.body,
        attachments=attachments,
    )


@router.post("/{email_id}/reply", response_model=TaskResult, summary="智能回复生成")
async def reply_email(email_id: int, db: AsyncSession = Depends(get_db), owner_id: str = Depends(get_owner_id)):
    email = await EmailService(db, owner_id).get_email(email_id)
    if not email:
        raise HTTPException(status_code=404, detail="邮件不存在")
    return await email_agent.reply_email(
        subject=email.subject, sender=email.sender, body=email.body
    )
