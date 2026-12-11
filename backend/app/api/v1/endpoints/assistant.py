import asyncio
import hashlib
import json
import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth import get_demo_role, get_optional_share_token, get_owner_id
from app.core.config import settings
from app.core.rate_limit import acquire_inflight, check_rate_limit, release_inflight
from app.db.session import SessionLocal, get_db
from app.models.assistant import Conversation, ConversationShare, Message, UploadedFile
from app.services import llm_service, minio_service
from app.utils.errors import public_message
from app.utils.paths import safe_generated_path, sanitize_filename

logger = logging.getLogger("assistant")

router = APIRouter()


async def _understand_uploaded_file(file_id: str, filename: str, object_key: str) -> None:
    """后台生成文件摘要，不阻塞上传响应。"""
    try:
        from app.services.document_understanding import understand_file

        summary = await understand_file(filename, object_key)
        if summary.get("error") is not None and summary.get("error"):
            return
        async with SessionLocal() as session:
            result = await session.execute(select(UploadedFile).where(UploadedFile.id == file_id))
            record = result.scalar_one_or_none()
            if not record:
                return
            record.summary = json.dumps(summary, ensure_ascii=False)
            await session.commit()
    except Exception as exc:
        logger.warning("上传后文件理解失败 %s: %s", filename, exc)

# 单次请求送入 LLM 的历史消息上限（约最近 10 轮）
MAX_HISTORY_MESSAGES = 20
# 历史消息总字符预算，超出则丢弃更早的消息（优先保留最新上下文）
MAX_HISTORY_CHARS = 6000

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".txt",
    ".md",
    ".csv",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    # H-05 安全修复：从上传白名单移除 .svg
    # SVG 可内嵌 <script>/onload 载荷，若被前端以 iframe 或 innerHTML 方式加载即触发存储型 XSS。
    # 如确需 SVG，请单独走清洗管道并强制 Content-Disposition: attachment。
    # ".svg",
    ".json",
    # 音频：允许上传；文本解析走 document_parser 占位说明（多模态入模后续接入）
    ".mp3",
    ".wav",
    ".m4a",
    ".aac",
    ".flac",
    ".ogg",
    ".opus",
    ".amr",
    ".wma",
    ".webm",
}
MAX_UPLOAD_SIZE = 50 * 1024 * 1024  # 50MB
MAX_IMAGE_UPLOAD_SIZE = 15 * 1024 * 1024  # 位图单独收紧，防粘贴/上传大图打满内存
MAX_CHAT_FILE_IDS = 10
_UPLOAD_READ_CHUNK = 64 * 1024

IMAGE_UPLOAD_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

# 非图片：由扩展名决定 Content-Type，不信任客户端声明
_EXT_CONTENT_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".amr": "audio/amr",
    ".wma": "audio/x-ms-wma",
    ".webm": "audio/webm",
}


async def _share_allows_conversation(
    db: AsyncSession, conversation_id: str, share_token: str | None
) -> bool:
    if not share_token:
        return False
    result = await db.execute(
        select(ConversationShare).where(
            ConversationShare.token == share_token,
            ConversationShare.conversation_id == conversation_id,
            ConversationShare.active.is_(True),
        )
    )
    return result.scalar_one_or_none() is not None


async def _get_owned_conversation(
    db: AsyncSession,
    conversation_id: str,
    owner_id: str,
    share_token: str | None = None,
) -> Conversation:
    result = await db.execute(select(Conversation).where(Conversation.id == conversation_id))
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="会话不存在")
    if conv.owner_id == owner_id:
        return conv
    if await _share_allows_conversation(db, conversation_id, share_token):
        return conv
    raise HTTPException(status_code=404, detail="会话不存在")


async def _validate_file_ids(
    db: AsyncSession, file_ids: list[str], owner_id: str
) -> list[str]:
    if not file_ids:
        return []
    if len(file_ids) > MAX_CHAT_FILE_IDS:
        raise HTTPException(status_code=400, detail=f"单次最多附加 {MAX_CHAT_FILE_IDS} 个文件")
    result = await db.execute(
        select(UploadedFile.id).where(
            UploadedFile.id.in_(file_ids),
            UploadedFile.owner_id == owner_id,
        )
    )
    allowed = {row[0] for row in result.all()}
    if len(allowed) != len(set(file_ids)):
        raise HTTPException(status_code=403, detail="无权访问所附文件")
    return file_ids


class ConversationCreate(BaseModel):
    title: str = "新对话"


class ConversationUpdate(BaseModel):
    title: str | None = None
    pinned: bool | None = None


class ChatRequest(BaseModel):
    message: str
    conversation_id: str | None = None
    file_ids: list[str] = Field(default_factory=list)
    stream: bool = True
    reply_style: str | None = None
    # 用户显式指定工具（工具选择器），跳过意图识别；须在 TOOL_NAMES 白名单内
    force_tool: str | None = None
    # 上网功能：仍做意图识别，仅对通用对话/联网类意图增强为 browser_tool
    web_search: bool = False

    @field_validator("reply_style")
    @classmethod
    def clamp_reply_style(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        from app.utils.reply_style import VALID_STYLES, normalize_style

        # 非法值归一为正式，避免任意字符串进入下游
        return normalize_style(v if v in VALID_STYLES else None)

    @field_validator("force_tool")
    @classmethod
    def clamp_force_tool(cls, v: str | None) -> str | None:
        if not v:
            return None
        name = v.strip()
        from app.agents.intent import TOOL_NAMES
        from app.agents.tools import register_default_tools
        from app.agents.base import get_registry

        register_default_tools()
        if name not in TOOL_NAMES or get_registry().get(name) is None:
            return None
        return name


@router.get("/tools")
async def list_assistant_tools():
    """返回助手可用 Tool 元数据（供前端「调用工具」选择器）。"""
    from app.agents.intent import TOOL_NAMES, TOOL_UI_META
    from app.agents.tool_calling import ToolCallingExecutor
    from app.agents.tools import register_default_tools

    register_default_tools()
    meta_by_name = {m["name"]: m for m in ToolCallingExecutor().list_tools()}
    items = []
    for name in TOOL_NAMES:
        base = meta_by_name.get(name, {"name": name, "description": "", "params_schema": {}})
        ui = TOOL_UI_META.get(name, {})
        items.append(
            {
                **base,
                "label": ui.get("label", name),
                "hint": ui.get("hint", base.get("description", "")),
                "requires_files": name in ("document_tool", "excel_tool"),
            }
        )
    return {"code": 0, "message": "ok", "data": items}


def _file_ids_str(ids: list[str]) -> str:
    return ",".join(ids)


def _parse_file_ids(raw: str) -> list[str]:
    if not raw:
        return []
    return [x for x in raw.split(",") if x]


def _parse_artifacts(raw: str) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _upload_file_payload(record: UploadedFile) -> dict[str, Any]:
    # 预览走鉴权内容接口，避免 MinIO 预签名 URL 泄露后未登录可访问
    return {
        "id": record.id,
        "filename": record.filename,
        "content_type": record.content_type,
        "size": record.size,
        "url": f"/api/v1/assistant/files/{record.id}/content",
    }


def _resolve_upload_content_type(ext: str, data: bytes, filename: str) -> str:
    """服务端决定 Content-Type：图片靠魔数，其它靠扩展名白名单。"""
    from app.services.image_gen_service import sniff_image_content_type

    if ext in IMAGE_UPLOAD_EXTENSIONS:
        sniffed = sniff_image_content_type(data, filename)
        if not sniffed:
            raise HTTPException(
                status_code=400,
                detail="文件内容不是有效图片（扩展名与内容不符），请重新上传真实图片",
            )
        return sniffed
    return _EXT_CONTENT_TYPES.get(ext, "application/octet-stream")


async def _read_upload_capped(file: UploadFile, max_bytes: int) -> bytes:
    """分块读取并在超限时立即拒绝，避免一次性读爆内存。"""
    buf = bytearray()
    while True:
        chunk = await file.read(_UPLOAD_READ_CHUNK)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"文件超过大小限制 {max_bytes // 1024 // 1024}MB",
            )
    return bytes(buf)


def _message_to_dict(m: Message, files_by_id: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    file_ids = _parse_file_ids(m.file_ids)
    files = [
        files_by_id[fid]
        for fid in file_ids
        if files_by_id and fid in files_by_id
    ]
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "file_ids": file_ids,
        "files": files,
        "artifacts": _parse_artifacts(m.artifacts),
        "stopped": bool(getattr(m, "stopped", False)),
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


async def _files_meta_map(
    db: AsyncSession, file_ids: list[str], owner_id: str
) -> dict[str, dict[str, Any]]:
    if not file_ids:
        return {}
    result = await db.execute(
        select(UploadedFile).where(
            UploadedFile.id.in_(file_ids),
            UploadedFile.owner_id == owner_id,
        )
    )
    return {f.id: _upload_file_payload(f) for f in result.scalars().all()}


def _dedupe_stopped_message_dicts(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """折叠连续、内容相同的 stopped 助手消息（取消双写遗留）。"""
    result: list[dict[str, Any]] = []
    for msg in messages:
        prev = result[-1] if result else None
        if (
            prev
            and prev.get("role") == "assistant"
            and msg.get("role") == "assistant"
            and bool(prev.get("stopped"))
            and bool(msg.get("stopped"))
            and (prev.get("content") or "").strip() == (msg.get("content") or "").strip()
        ):
            result[-1] = msg
            continue
        result.append(msg)
    return result


async def _append_message_artifact(
    db: AsyncSession,
    *,
    message_id: str,
    conversation_id: str,
    owner_id: str,
    artifact: dict[str, Any],
) -> None:
    result = await db.execute(
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Conversation.owner_id == owner_id,
        )
    )
    msg = result.scalar_one_or_none()
    if not msg:
        return
    existing = _parse_artifacts(msg.artifacts)
    name = artifact.get("name") or artifact.get("filename")
    if name and any((a.get("name") or a.get("filename")) == name for a in existing):
        return
    existing.append(artifact)
    msg.artifacts = json.dumps(existing, ensure_ascii=False)
    await db.commit()


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _get_or_create_conversation(
    db: AsyncSession,
    conversation_id: str | None,
    title_hint: str,
    owner_id: str,
    share_token: str | None = None,
) -> Conversation:
    if conversation_id:
        return await _get_owned_conversation(db, conversation_id, owner_id, share_token)

    title = title_hint.strip()[:40] or "新对话"
    conv = Conversation(title=title, owner_id=owner_id)
    db.add(conv)
    await db.flush()
    await db.refresh(conv)
    return conv


async def _file_context(db: AsyncSession, file_ids: list[str], owner_id: str) -> str:
    if not file_ids:
        return ""
    result = await db.execute(
        select(UploadedFile).where(
            UploadedFile.id.in_(file_ids),
            UploadedFile.owner_id == owner_id,
        )
    )
    files = result.scalars().all()
    if not files:
        return ""
    lines = [f"- {f.filename} ({f.size} bytes, {f.content_type})" for f in files]
    # 已有文件理解摘要（JSON）则一并注入上下文；无摘要时同步理解，避免上传后立即对话读不到内容
    summary_lines: list[str] = []
    for f in files:
        if not f.summary:
            try:
                from app.services.document_understanding import understand_file

                summary = await understand_file(f.filename, f.object_key)
                if summary.get("error") is None:
                    f.summary = json.dumps(summary, ensure_ascii=False)
                    await db.commit()
            except Exception as exc:
                logger.warning("同步文件理解失败 %s: %s", f.filename, exc)
        if f.summary:
            try:
                data = json.loads(f.summary)
                summary_lines.append(
                    f"「{f.filename}」摘要：{data.get('summary') or ''}"
                    + ("；要点：" + "；".join(data.get("key_points") or []) if data.get("key_points") else "")
                )
            except json.JSONDecodeError:
                continue
    text = "用户上传的附件：\n" + "\n".join(lines)
    if summary_lines:
        text += "\n文件理解摘要：\n" + "\n".join(summary_lines)
    return text


@router.get("/config")
async def assistant_config():
    model = (settings.llm_model or "").strip()
    if model.startswith("ep-"):
        label = f"火山方舟 · {model}"
    elif model:
        label = model
    else:
        label = "未配置（请在 .env 设置 LLM_MODEL）"
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "llm_model": model,
            "model_label": label,
            "llm_provider": settings.llm_provider,
        },
    }


@router.get("/conversations")
async def list_conversations(
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    result = await db.execute(
        select(Conversation)
        .where(Conversation.owner_id == owner_id)
        .order_by(Conversation.pinned.desc(), Conversation.updated_at.desc())
    )
    items = result.scalars().all()
    return {
        "code": 0,
        "message": "ok",
        "data": [
            {
                "id": c.id,
                "title": c.title,
                "pinned": bool(c.pinned),
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            }
            for c in items
        ],
    }


@router.post("/conversations")
async def create_conversation(
    body: ConversationCreate,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    conv = Conversation(title=body.title or "新对话", owner_id=owner_id)
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return {
        "code": 0,
        "message": "ok",
        "data": {"id": conv.id, "title": conv.title, "pinned": bool(conv.pinned)},
    }


@router.patch("/conversations/{conversation_id}")
async def update_conversation(
    conversation_id: str,
    body: ConversationUpdate,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    conv = await _get_owned_conversation(db, conversation_id, owner_id)
    if body.title is not None:
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="标题不能为空")
        conv.title = title[:80]
    if body.pinned is not None:
        conv.pinned = body.pinned
    await db.commit()
    await db.refresh(conv)
    return {
        "code": 0,
        "message": "ok",
        "data": {"id": conv.id, "title": conv.title, "pinned": bool(conv.pinned)},
    }


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    conv = await _get_owned_conversation(db, conversation_id, owner_id)
    await db.execute(delete(Message).where(Message.conversation_id == conversation_id))
    await db.delete(conv)
    await db.commit()
    return {"code": 0, "message": "ok", "data": {"id": conversation_id}}


@router.post("/conversations/{conversation_id}/share")
async def create_share_link(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    conv = await _get_owned_conversation(db, conversation_id, owner_id)
    # 新链接生成后，该会话此前所有分享链接立即失效
    await db.execute(
        update(ConversationShare)
        .where(ConversationShare.conversation_id == conversation_id)
        .values(active=False)
    )
    token = uuid.uuid4().hex + uuid.uuid4().hex[:8]
    share = ConversationShare(token=token, conversation_id=conversation_id, active=True)
    db.add(share)
    await db.commit()
    await db.refresh(share)
    return {
        "code": 0,
        "message": "ok",
        "data": {"token": share.token, "conversation_id": conversation_id, "title": conv.title},
    }


@router.get("/shares/{token}")
async def get_shared_conversation(token: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(ConversationShare)
        .where(ConversationShare.token == token, ConversationShare.active.is_(True))
        .options(selectinload(ConversationShare.conversation).selectinload(Conversation.messages))
    )
    share = result.scalar_one_or_none()
    if not share or not share.conversation:
        raise HTTPException(status_code=404, detail="分享链接已失效或不存在")
    conv = share.conversation
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "id": conv.id,
            "title": conv.title,
            "share_token": token,
            "messages": _dedupe_stopped_message_dicts(
                [_message_to_dict(m) for m in conv.messages]
            ),
        },
    }


_STT_EXTENSIONS = {
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".amr", ".wma", ".webm",
}
_STT_MAX_UPLOAD = 5 * 1024 * 1024  # 与 llm_service._STT_MAX_BYTES 对齐
_STT_READ_CHUNK = 64 * 1024


def _looks_like_audio(data: bytes, ext: str) -> bool:
    """轻量魔数校验，防止仅靠扩展名伪装上传。"""
    if len(data) < 12:
        return False
    if data[:4] == b"\x1a\x45\xdf\xa3":  # EBML: webm/mkv
        return True
    if data[:4] == b"OggS":
        return True
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return True
    if data[:4] == b"fLaC":
        return True
    if data[:4] == b"ftyp" or data[4:8] == b"ftyp":  # m4a/mp4/aac container
        return True
    if data[:3] == b"ID3":
        return True
    # MPEG frame sync
    if data[0] == 0xFF and (data[1] & 0xE0) == 0xE0:
        return True
    if data[:6] == b"#!AMR\n" or data[:9] == b"#!AMR-WB\n":
        return True
    # WMA/ASF
    if data[:16] == b"\x30\x26\xb2\x75\x8e\x66\xcf\x11\xa6\xd9\x00\xaa\x00\x62\xce\x6c":
        return True
    # 部分浏览器 webm 切片可能不带完整 EBML；扩展名可信且体积正常时放行
    if ext == ".webm" and len(data) >= 256:
        return True
    return False


async def _read_upload_limited(file: UploadFile, max_bytes: int) -> bytes:
    buf = bytearray()
    while True:
        chunk = await file.read(_STT_READ_CHUNK)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"音频超过大小限制 {max_bytes // 1024 // 1024}MB",
            )
    return bytes(buf)


@router.post("/stt")
async def speech_to_text(
    file: UploadFile = File(...),
    owner_id: str = Depends(get_owner_id),
):
    """听写：将短音频片段送入方舟多模态转写为文字。"""
    check_rate_limit(owner_id, "assistant:stt")
    acquire_inflight(owner_id, "assistant:stt")
    try:
        if not llm_service.llm_configured():
            raise HTTPException(status_code=503, detail="未配置 LLM，无法进行语音转写")

        filename = sanitize_filename(file.filename or "audio.webm")
        ext = Path(filename).suffix.lower() or ".webm"
        if ext not in _STT_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"不支持的音频类型: {ext}，仅支持 {', '.join(sorted(_STT_EXTENSIONS))}",
            )

        ct = (file.content_type or "").lower()
        if ct and not (
            ct.startswith("audio/")
            or ct in {"application/octet-stream", "video/webm", "application/ogg"}
        ):
            raise HTTPException(status_code=400, detail=f"不支持的 Content-Type: {ct}")

        data = await _read_upload_limited(file, _STT_MAX_UPLOAD)
        if not data:
            raise HTTPException(status_code=400, detail="音频内容为空")
        if not _looks_like_audio(data, ext):
            raise HTTPException(status_code=400, detail="文件内容不像有效音频，请重新录音后上传")

        try:
            text = await llm_service.transcribe_audio(
                data,
                filename=filename if Path(filename).suffix else f"{filename}{ext}",
                content_type=file.content_type,
            )
        except llm_service.LLMQuotaExceededError as exc:
            raise HTTPException(status_code=402, detail=public_message(exc)) from exc
        except llm_service.LLMTimeoutError as exc:
            raise HTTPException(status_code=504, detail=public_message(exc)) from exc
        except llm_service.LLMRetryableError as exc:
            raise HTTPException(status_code=503, detail=public_message(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("语音转写失败")
            detail = str(exc).strip() or public_message(exc)
            raise HTTPException(status_code=502, detail=detail) from exc

        return {"code": 0, "message": "ok", "data": {"text": text}}
    finally:
        release_inflight(owner_id, "assistant:stt")


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    share_token: str | None = Depends(get_optional_share_token),
):
    await _get_owned_conversation(db, conversation_id, owner_id, share_token)
    result = await db.execute(
        select(Conversation)
        .where(Conversation.id == conversation_id)
        .options(selectinload(Conversation.messages))
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="会话不存在")
    all_file_ids: list[str] = []
    for m in conv.messages:
        all_file_ids.extend(_parse_file_ids(m.file_ids))
    files_by_id = await _files_meta_map(db, list(dict.fromkeys(all_file_ids)), owner_id)
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "id": conv.id,
            "title": conv.title,
            "messages": _dedupe_stopped_message_dicts(
                [_message_to_dict(m, files_by_id) for m in conv.messages]
            ),
        },
    }


@router.get("/files/lookup")
async def lookup_uploaded_file(
    filename: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    """按文件名查找当前用户已上传文件（用于重复上传后自动引用）。"""
    name = sanitize_filename(filename.strip())
    if not name:
        raise HTTPException(status_code=400, detail="文件名不能为空")
    result = await db.execute(
        select(UploadedFile)
        .where(
            UploadedFile.owner_id == owner_id,
            UploadedFile.filename == name,
        )
        .order_by(UploadedFile.created_at.desc())
        .limit(1)
    )
    record = result.scalars().first()
    if not record:
        raise HTTPException(status_code=404, detail="未找到已上传文件")
    return {"code": 0, "message": "ok", "data": _upload_file_payload(record)}


@router.get("/files/{file_id}")
async def get_uploaded_file_meta(
    file_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    from app.services.file_registry import require_file_owner

    try:
        record = await require_file_owner(db, file_id, owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail="文件不存在") from exc
    return {"code": 0, "message": "ok", "data": _upload_file_payload(record)}


@router.get("/files/{file_id}/content")
async def download_uploaded_file_content(
    file_id: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    """鉴权下载/预览已上传文件（替代 MinIO 预签名直链）。"""
    from app.services.file_registry import require_file_owner

    try:
        record = await require_file_owner(db, file_id, owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail="文件不存在") from exc

    try:
        data = minio_service.download_bytes(record.object_key)
    except Exception as exc:
        raise HTTPException(
            status_code=404, detail=public_message(exc, category="storage")
        ) from exc
    if not data:
        raise HTTPException(status_code=404, detail="文件不存在")

    media = (record.content_type or "application/octet-stream").split(";")[0].strip()
    ext = Path(record.filename or "").suffix.lower()
    # 图片允许 inline 预览；其它一律 attachment，降低被当成页面执行的风险
    is_image = ext in IMAGE_UPLOAD_EXTENSIONS and media.startswith("image/")
    safe_name = sanitize_filename(record.filename).replace('"', "").replace("\\", "")
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=60",
        "Content-Disposition": (
            f'inline; filename="{safe_name}"'
            if is_image
            else f'attachment; filename="{safe_name}"'
        ),
    }
    return Response(content=data, media_type=media, headers=headers)


@router.post("/upload")
async def upload_file(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    check_rate_limit(owner_id, "assistant:upload")
    acquire_inflight(owner_id, "assistant:upload")
    try:
        # H-07：文件名净化后再入库/入对象键，避免路径符/控制字符污染下游
        filename = sanitize_filename(file.filename or "unnamed")
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"不支持的文件类型: {ext or '无扩展名'}，仅支持 {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            )

        size_cap = MAX_IMAGE_UPLOAD_SIZE if ext in IMAGE_UPLOAD_EXTENSIONS else MAX_UPLOAD_SIZE
        data = await _read_upload_capped(file, size_cap)
        if len(data) == 0:
            raise HTTPException(status_code=400, detail="文件内容为空")

        # 服务端决定 Content-Type（图片魔数校验）；不信任客户端声明
        content_type = _resolve_upload_content_type(ext, data, filename)

        # 内容级重复检测：sha256 相同即视为重复文件（与文件名无关）
        content_hash = hashlib.sha256(data).hexdigest()
        dup_result = await db.execute(
            select(UploadedFile).where(
                UploadedFile.owner_id == owner_id,
                UploadedFile.content_hash == content_hash,
            )
        )
        dup = dup_result.scalars().first()
        if dup:
            return JSONResponse(
                status_code=409,
                content={
                    "code": 409,
                    "message": f"文件内容与已上传文件「{dup.filename}」完全一致，请勿重复上传",
                    "data": {"existing_file": _upload_file_payload(dup)},
                },
            )

        file_id = str(uuid.uuid4())
        object_key = f"uploads/{file_id}/{filename}"
        try:
            minio_service.upload_bytes(
                object_key=object_key,
                data=data,
                content_type=content_type,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=503, detail=public_message(exc, category="storage")
            ) from exc

        record = UploadedFile(
            id=file_id,
            owner_id=owner_id,
            filename=filename,
            content_type=content_type,
            size=len(data),
            content_hash=content_hash,
            object_key=object_key,
            bucket=settings.minio_bucket,
        )
        db.add(record)
        await db.commit()
        await db.refresh(record)

        # Document Understanding 放到后台，避免进度条卡在 100% 等待 LLM
        background_tasks.add_task(
            _understand_uploaded_file, record.id, record.filename, record.object_key
        )

        return {
            "code": 0,
            "message": "ok",
            "data": _upload_file_payload(record),
        }
    finally:
        release_inflight(owner_id, "assistant:upload")


@router.post("/chat")
async def chat(
    body: ChatRequest,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    share_token: str | None = Depends(get_optional_share_token),
    demo_role: str = Depends(get_demo_role),
):
    check_rate_limit(owner_id, "assistant:chat")
    if not body.message.strip():
        raise HTTPException(status_code=400, detail="消息不能为空")

    file_ids = await _validate_file_ids(db, body.file_ids, owner_id)
    conv = await _get_or_create_conversation(
        db, body.conversation_id, body.message, owner_id, share_token
    )
    file_note = await _file_context(db, file_ids, owner_id)

    from app.agents.assistant_agent import AssistantAgent

    agent = AssistantAgent(db, conv.id, role=demo_role)
    request = {
        "message": body.message,
        "file_ids": file_ids,
        "file_note": file_note,
        "owner_id": owner_id,
        "reply_style": body.reply_style,
        "force_tool": body.force_tool,
        "web_search": body.web_search,
    }

    if not body.stream:
        try:
            reply = await agent.run_once(request)
            message_id = await agent.save_assistant(reply)
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=public_message(exc, category="llm")
            ) from exc
        data: dict[str, Any] = {
            "content": reply,
            "conversation_id": conv.id,
            "message_id": message_id,
            "tool": agent.last_tool_name,
        }
        result = agent.last_result
        if result is not None:
            if getattr(result, "data", None) is not None:
                data["output"] = result.data
            if getattr(result, "artifacts", None):
                data["artifacts"] = result.artifacts
            if getattr(result, "next_action", None) is not None:
                data["next_action"] = result.next_action
        return {"code": 0, "message": "ok", "data": data}

    async def event_generator():
        queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=32)
        shared_chunks: list[str] = []
        saved = False
        # 取消时 producer CancelledError 与 consumer finally 可能并发进 persist_stopped
        persist_lock = asyncio.Lock()

        # ── 首字 SLA ──────────────────────────────────────────
        # 目标：用户发出消息后 assistant_first_token_budget_seconds 内界面必出字。
        loop = asyncio.get_running_loop()
        started_at = loop.time()
        first_delta_at: list[float | None] = [None]
        first_delta_event = asyncio.Event()
        budget = float(settings.assistant_first_token_budget_seconds)
        margin = float(settings.assistant_first_token_margin_seconds)
        watchdog_delay = max(0.3, budget - margin)

        async def first_token_watchdog() -> None:
            """预算内仍无真实 delta 时立即推送可见文字，保证首字指标硬达标。

            该文字仅用于前端即时反馈：不写 shared_chunks、不落库，
            done.content 为真实完整内容，前端 onDone 会覆盖它。
            """
            try:
                await asyncio.wait_for(first_delta_event.wait(), timeout=watchdog_delay)
                return
            except asyncio.TimeoutError:
                pass
            except asyncio.CancelledError:
                return
            try:
                queue.put_nowait(_sse({"type": "delta", "content": "正在为你组织答案…"}))
                logger.warning(
                    "[assistant] 首字超过 %.1fs，已触发 SLA 兜底提示", watchdog_delay
                )
            except asyncio.QueueFull:
                pass

        async def persist_stopped() -> None:
            """统一：手动停止 / SSE 取消 / 网络异常 —— 截断 AI 回复落库并打 stopped。

            即使用户瞬间停止（尚无 delta），也保存空内容助手消息，保证与用户 Query 成对可回溯。
            若该轮用户消息后已有任意助手回复（完整或 stopped），则跳过，避免双写。
            """
            nonlocal saved
            async with persist_lock:
                if saved:
                    return
                try:
                    # 含已落库的 stopped：防止取消路径并发双写两条「已停止生成」
                    if await agent.has_assistant_after_latest_user():
                        saved = True
                        logger.info("该轮已有助手回复，跳过 stopped 落库（防双写）")
                        return
                except BaseException:
                    logger.warning(
                        "检查助手回复是否已落库失败，继续尝试 stopped 落库",
                        exc_info=True,
                    )

                last_err: BaseException | None = None
                for attempt in range(1, 4):
                    try:
                        await agent.save_assistant_independent(
                            "".join(shared_chunks), stopped=True
                        )
                        saved = True
                        return
                    except BaseException as exc:
                        last_err = exc
                        logger.warning(
                            "截断回复落库失败 attempt=%s/3", attempt, exc_info=True
                        )
                        if attempt < 3:
                            try:
                                await asyncio.sleep(0.15 * attempt)
                            except asyncio.CancelledError:
                                # 仍尽量再试一次独立落库
                                pass
                if last_err is not None:
                    logger.error("截断回复落库最终失败: %s", last_err)

        async def producer():
            nonlocal saved
            try:
                await queue.put(_sse({"type": "meta", "conversation_id": conv.id}))
                async for piece in agent.run_stream(request):
                    if first_delta_at[0] is None:
                        first_delta_at[0] = loop.time()
                        first_delta_event.set()
                    shared_chunks.append(piece)
                    await queue.put(_sse({"type": "delta", "content": piece}))

                full = "".join(shared_chunks)
                # 先落库；若 commit 后在 refresh 处被取消，下方 CancelledError 会查库防双写
                message_id = await agent.save_assistant(full, stopped=False)
                saved = True
                done: dict[str, Any] = {
                    "type": "done",
                    "conversation_id": conv.id,
                    "message_id": message_id,
                    "content": full,
                    "tool": agent.last_tool_name,
                    "stopped": False,
                    "first_token_ms": (
                        int((first_delta_at[0] - started_at) * 1000)
                        if first_delta_at[0] is not None
                        else None
                    ),
                    "first_token_budget_ms": int(budget * 1000),
                }
                result = agent.last_result
                if result is not None:
                    if getattr(result, "data", None) is not None:
                        done["output"] = result.data
                    if getattr(result, "artifacts", None):
                        done["artifacts"] = result.artifacts
                    if getattr(result, "next_action", None) is not None:
                        done["next_action"] = result.next_action
                await queue.put(_sse(done))
            except asyncio.CancelledError:
                # 客户端 Abort / 请求取消：与异常断开同一套落库逻辑
                await persist_stopped()
                raise
            except Exception as exc:
                await persist_stopped()
                await queue.put(
                    _sse(
                        {
                            "type": "error",
                            "message": public_message(exc, category="llm"),
                            "tool": agent.last_tool_name,
                            "stopped": True,
                        }
                    )
                )
            finally:
                # put_nowait：客户端断开时消费者已停止，queue 可能已满，
                # 阻塞 put(None) 会永远挂起（没有消费者会取走），改用非阻塞
                try:
                    queue.put_nowait(None)
                except asyncio.QueueFull:
                    logger.warning("SSE 队列已满，跳过结束标记（客户端可能已断开）")

        task = asyncio.create_task(producer())
        watchdog_task = asyncio.create_task(first_token_watchdog())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield _sse({"type": "heartbeat"})
                    continue
                if item is None:
                    break
                yield item
        finally:
            if not watchdog_task.done():
                watchdog_task.cancel()
            if not task.done():
                task.cancel()
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
            # 兜底：当前协程可能已被取消（uvicorn 取消请求 task），
            # 任何 await 都会立即抛 CancelledError，必须用独立 task + shield
            # 让保存继续在后台完成，避免中断场景丢失回复。
            if not saved:
                save_task = asyncio.create_task(persist_stopped())
                try:
                    await asyncio.shield(save_task)
                except asyncio.CancelledError:
                    pass

    return StreamingResponse(event_generator(), media_type="text/event-stream")


# ────────────────────── Word 文档生成与下载 ──────────────────────


class DocxGenerateRequest(BaseModel):
    title: str
    content: str
    message_id: str | None = None
    conversation_id: str | None = None


@router.post("/docx/generate")
async def generate_docx(
    body: DocxGenerateRequest,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    """从 AI 生成的 Markdown 内容创建 Word 文档"""
    check_rate_limit(owner_id, "assistant:docx")
    if not body.content.strip():
        raise HTTPException(status_code=400, detail="文档内容不能为空")
    try:
        from app.services.artifact_registry import register_artifact
        from app.services.docx_service import generate_docx_from_ai

        artifact = generate_docx_from_ai(body.title, body.content)
        await register_artifact(db, artifact["name"], owner_id)
        if body.message_id and body.conversation_id:
            await _append_message_artifact(
                db,
                message_id=body.message_id,
                conversation_id=body.conversation_id,
                owner_id=owner_id,
                artifact=artifact,
            )
        return {
            "code": 0,
            "message": "ok",
            "data": artifact,
        }
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=public_message(exc, category="docx")
        ) from exc


@router.get("/docx/download/{filename}")
async def download_docx(
    filename: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    """下载生成的 Word 文档"""
    from app.services.artifact_registry import verify_artifact_owner

    try:
        await verify_artifact_owner(db, filename, owner_id)
        path = safe_generated_path(filename)
    except PermissionError:
        raise HTTPException(status_code=404, detail="文件不存在") from None
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="文件不存在") from None
    return FileResponse(
        path=path,
        filename=path.name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@router.get("/images/{filename}")
async def download_generated_image(
    filename: str,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    """下载助手文生图 / 图生图产物（本地 generated/，失败时回落 MinIO）。"""
    from app.services.artifact_registry import verify_artifact_owner
    from app.utils.paths import SAFE_ARTIFACT_NAME

    safe = Path(filename).name
    if safe != filename or ".." in filename or not SAFE_ARTIFACT_NAME.match(safe):
        raise HTTPException(status_code=404, detail="文件不存在")
    try:
        await verify_artifact_owner(db, safe, owner_id)
    except PermissionError:
        raise HTTPException(status_code=404, detail="文件不存在") from None

    data: bytes | None = None
    media = "image/png"
    lower = safe.lower()
    if lower.endswith(".jpg") or lower.endswith(".jpeg"):
        media = "image/jpeg"
    elif lower.endswith(".webp"):
        media = "image/webp"
    elif lower.endswith(".gif"):
        media = "image/gif"

    try:
        path = safe_generated_path(safe)
        data = path.read_bytes()
    except FileNotFoundError:
        object_key = f"assistant/images/{safe}"
        try:
            data = minio_service.download_bytes(object_key)
        except Exception:
            data = None

    if not data:
        raise HTTPException(status_code=404, detail="文件不存在")
    return Response(content=data, media_type=media)
