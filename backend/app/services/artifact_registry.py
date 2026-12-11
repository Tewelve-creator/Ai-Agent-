"""登记 generated/ 产物归属，下载时校验 owner。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.assistant import GeneratedArtifact


async def register_artifact(db: AsyncSession, filename: str, owner_id: str) -> None:
    if not filename or not owner_id:
        return
    existing = await db.execute(
        select(GeneratedArtifact).where(GeneratedArtifact.filename == filename)
    )
    if existing.scalar_one_or_none():
        return
    db.add(GeneratedArtifact(filename=filename, owner_id=owner_id))
    await db.commit()


async def verify_artifact_owner(
    db: AsyncSession, filename: str, owner_id: str
) -> None:
    result = await db.execute(
        select(GeneratedArtifact).where(GeneratedArtifact.filename == filename)
    )
    record = result.scalar_one_or_none()
    if not record or record.owner_id != owner_id:
        raise PermissionError("artifact access denied")
