"""统一文件元数据与所有权校验。"""

from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.assistant import UploadedFile


async def register_file(
    db: AsyncSession,
    *,
    file_id: str,
    owner_id: str,
    filename: str,
    size: int,
    object_key: str,
    content_type: str = "application/octet-stream",
    content: bytes | None = None,
) -> UploadedFile:
    existing = await db.scalar(select(UploadedFile).where(UploadedFile.id == file_id))
    if existing:
        if existing.owner_id != owner_id:
            raise PermissionError("file id already belongs to another owner")
        return existing
    record = UploadedFile(
        id=file_id,
        owner_id=owner_id,
        filename=filename,
        content_type=content_type,
        size=size,
        content_hash=hashlib.sha256(content).hexdigest() if content is not None else "",
        object_key=object_key,
        bucket=settings.minio_bucket,
        summary="",
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return record


async def require_file_owner(db: AsyncSession, file_id: str, owner_id: str) -> UploadedFile:
    record = await db.scalar(
        select(UploadedFile).where(
            UploadedFile.id == file_id,
            UploadedFile.owner_id == owner_id,
        )
    )
    if not record:
        raise PermissionError("file access denied")
    return record
