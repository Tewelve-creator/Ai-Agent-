"""邮件 Agent - 业务 Service 层（Router 只做参数接收与响应包装）"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.email import Email
from app.schemas.email import (
    AttachmentMeta,
    EmailCreate,
    EmailDetail,
    EmailListData,
    EmailListItem,
    EmailUpdate,
)
from app.services.eml_parser_service import parse_eml_bytes
from app.services.minio_storage import minio_storage

FOLDER_KEYS = ["inbox", "starred", "sent", "drafts", "trash", "spam", "archived"]
CATEGORY_KEYS = ["客户沟通", "项目交付", "合同商务", "财务相关", "市场活动"]


def _norm_email(value: str | None) -> str:
    return (value or "").strip().lower()


def _mailbox_clause(account_email: str | None):
    """严格按登录邮箱隔离：新账号看不到其他账号/历史共享数据。"""
    addr = _norm_email(account_email)
    if not addr or addr in {"未登录", "未登录邮箱"}:
        return Email.id < 0
    return func.lower(Email.mailbox) == addr


def _snippet_from(body: str, snippet: str | None) -> str:
    if snippet:
        return snippet
    text = (body or "").replace("\n", " ").strip()
    return text[:80] + ("…" if len(text) > 80 else "")


def _normalize_attachments(raw: list[Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in raw or []:
        if hasattr(item, "model_dump"):
            result.append(item.model_dump())
        elif isinstance(item, dict):
            result.append(dict(item))
    return result


def _to_list_item(row: Email) -> EmailListItem:
    return EmailListItem(
        id=row.id,
        subject=row.subject,
        sender=row.sender,
        recipients=row.recipients,
        snippet=row.snippet or _snippet_from(row.body, None),
        status=row.status,
        folder=row.folder,
        is_starred=row.is_starred,
        category=row.category or "",
        is_external=row.is_external,
        has_attachment=bool(row.attachment_meta),
        source=getattr(row, "source", None) or "demo",
        received_at=row.received_at,
    )


def _to_detail(row: Email) -> EmailDetail:
    base = _to_list_item(row)
    attachments = [AttachmentMeta(**a) for a in _normalize_attachments(row.attachment_meta or [])]
    return EmailDetail(
        **base.model_dump(),
        body=row.body,
        attachment_meta=attachments,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class EmailService:
    def __init__(self, db: AsyncSession, owner_id: str = ""):
        self.db = db
        self.owner_id = (owner_id or "").strip()

    def _owner_clause(self):
        return Email.owner_id == self.owner_id if self.owner_id else Email.id < 0

    async def ensure_seed(self) -> None:
        """不再注入演示种子；启动时清理残留 demo 邮件，只保留 upload/system。"""
        rows = (await self.db.scalars(select(Email).where(Email.source == "demo"))).all()
        if not rows:
            return
        for row in rows:
            await self.db.delete(row)
        await self.db.commit()
        print(f"[email] purged {len(rows)} demo seed emails")

    async def _refresh_seed_content(self) -> None:
        """历史方法：演示种子已停用，保留空实现避免外部误调。"""
        return

    def _create_entity(self, payload: EmailCreate) -> Email:
        now = datetime.now(timezone.utc)
        attachments = _normalize_attachments(payload.attachment_meta)
        return Email(
            owner_id=self.owner_id,
            subject=payload.subject,
            sender=payload.sender,
            recipients=payload.recipients,
            body=payload.body,
            status=payload.status,
            folder="inbox" if payload.folder == "starred" else payload.folder,
            is_starred=payload.is_starred or payload.folder == "starred",
            category=payload.category,
            is_external=payload.is_external,
            snippet=_snippet_from(payload.body, payload.snippet),
            source=payload.source or "upload",
            mailbox=_norm_email(payload.mailbox),
            attachment_meta=attachments,
            received_at=payload.received_at or now,
            created_at=now,
            updated_at=now,
        )

    def _apply_filters(
        self,
        stmt: Select[Any],
        *,
        folder: str | None,
        status: str | None,
        keyword: str | None,
        category: str | None,
        source: str | None = "all",
        account_email: str | None = None,
    ) -> Select[Any]:
        if source == "upload":
            # 真实邮箱：.eml 导入 + 系统会议邀请
            stmt = stmt.where(or_(Email.source == "upload", Email.source == "system"))
        elif source == "demo":
            stmt = stmt.where(Email.source == "demo")

        stmt = stmt.where(self._owner_clause())

        if folder == "starred":
            stmt = stmt.where(Email.is_starred.is_(True))
        elif folder:
            stmt = stmt.where(Email.folder == folder)

        if status in {"unread", "read", "archived"}:
            stmt = stmt.where(Email.status == status)

        if category:
            stmt = stmt.where(Email.category == category)

        if keyword and keyword.strip():
            like = f"%{keyword.strip()}%"
            stmt = stmt.where(
                or_(
                    Email.subject.ilike(like),
                    Email.sender.ilike(like),
                    Email.body.ilike(like),
                    Email.snippet.ilike(like),
                )
            )
        return stmt

    async def list_emails(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        folder: str | None = "inbox",
        status: str | None = None,
        keyword: str | None = None,
        category: str | None = None,
        source: str | None = "all",
        account_email: str | None = None,
    ) -> EmailListData:
        await self.ensure_seed()
        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)
        source = source if source in {"demo", "upload", "all"} else "all"
        account = _norm_email(account_email)

        base = select(Email)
        filtered = self._apply_filters(
            base,
            folder=folder,
            status=status,
            keyword=keyword,
            category=category,
            source=source,
            account_email=account,
        )
        total = await self.db.scalar(select(func.count()).select_from(filtered.subquery())) or 0
        rows = (
            await self.db.scalars(
                filtered.order_by(Email.received_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()

        unread_stmt = (
            select(func.count())
            .select_from(Email)
            .where(Email.status == "unread")
            .where(self._owner_clause())
        )
        src_clause = self._source_clause(source)
        if src_clause is not None:
            unread_stmt = unread_stmt.where(src_clause)

        return EmailListData(
            items=[_to_list_item(r) for r in rows],
            total=int(total),
            page=page,
            page_size=page_size,
            folder_counts=await self._folder_counts(source, account),
            category_counts=await self._category_counts(source, account),
            unread_total=int(await self.db.scalar(unread_stmt) or 0),
            storage={"used_gb": 0.0 if total == 0 else 2.4, "total_gb": 10.0},
            account={
                "email": account or "未登录",
                "synced_at": datetime.now(timezone.utc).strftime("%H:%M"),
            },
            source=source,
        )

    def _source_clause(self, source: str):
        if source == "upload":
            return or_(Email.source == "upload", Email.source == "system")
        if source == "demo":
            return Email.source == "demo"
        return None

    async def _folder_counts(self, source: str, account_email: str | None = None) -> dict[str, int]:
        counts = {k: 0 for k in FOLDER_KEYS}
        stmt = select(Email.folder, func.count()).where(self._owner_clause())
        clause = self._source_clause(source)
        if clause is not None:
            stmt = stmt.where(clause)
        rows = await self.db.execute(stmt.group_by(Email.folder))
        for folder, cnt in rows.all():
            if folder in counts:
                counts[folder] = int(cnt)
        starred_stmt = (
            select(func.count())
            .select_from(Email)
            .where(Email.is_starred.is_(True))
            .where(self._owner_clause())
        )
        if clause is not None:
            starred_stmt = starred_stmt.where(clause)
        counts["starred"] = int(await self.db.scalar(starred_stmt) or 0)
        return counts

    async def _category_counts(self, source: str, account_email: str | None = None) -> dict[str, int]:
        counts = {k: 0 for k in CATEGORY_KEYS}
        stmt = select(Email.category, func.count()).where(self._owner_clause())
        clause = self._source_clause(source)
        if clause is not None:
            stmt = stmt.where(clause)
        rows = await self.db.execute(stmt.group_by(Email.category))
        for category, cnt in rows.all():
            if category in counts:
                counts[category] = int(cnt)
        return counts

    async def get_email(self, email_id: int) -> EmailDetail | None:
        await self.ensure_seed()
        row = await self.db.scalar(
            select(Email).where(Email.id == email_id, self._owner_clause())
        )
        return _to_detail(row) if row else None

    async def create_email(self, payload: EmailCreate) -> EmailDetail:
        entity = self._create_entity(payload)
        self.db.add(entity)
        minio_storage.ensure_seed_attachments(_normalize_attachments(payload.attachment_meta))
        await self.db.commit()
        await self.db.refresh(entity)
        return _to_detail(entity)

    async def import_eml_files(
        self,
        files: list[tuple[str, bytes]],
        *,
        mailbox: str | None = None,
    ) -> tuple[list, list[dict[str, str]]]:
        imported = []
        failed: list[dict[str, str]] = []
        box = _norm_email(mailbox)
        for filename, raw in files:
            try:
                if not filename.lower().endswith(".eml"):
                    raise ValueError("仅支持 .eml 文件")
                payload = parse_eml_bytes(raw, filename=filename)
                if box:
                    payload.mailbox = box
                imported.append(await self.create_email(payload))
            except Exception as exc:
                failed.append({"filename": filename, "error": str(exc)[:240]})
        return imported, failed

    async def update_email(self, email_id: int, payload: EmailUpdate) -> EmailDetail | None:
        row = await self.db.scalar(
            select(Email).where(Email.id == email_id, self._owner_clause())
        )
        if not row:
            return None

        data = payload.model_dump(exclude_unset=True)
        # starred 是虚拟文件夹，不能写入 folder 字段
        if data.get("folder") == "starred":
            data.pop("folder")
            data["is_starred"] = True

        for key, value in data.items():
            setattr(row, key, value)

        if payload.folder == "archived":
            row.status = "archived"
        if payload.folder == "trash":
            # 删除（软删）：移动到已删除
            row.folder = "trash"

        row.updated_at = datetime.now(timezone.utc)
        await self.db.commit()
        await self.db.refresh(row)
        return _to_detail(row)

    async def delete_email(self, email_id: int, *, hard: bool = False) -> bool:
        """默认软删除到 trash；hard=True 时物理删除。"""
        row = await self.db.scalar(
            select(Email).where(Email.id == email_id, self._owner_clause())
        )
        if not row:
            return False
        if hard:
            await self.db.delete(row)
        else:
            row.folder = "trash"
            row.updated_at = datetime.now(timezone.utc)
        await self.db.commit()
        return True

    async def get_attachment(self, email_id: int, index: int) -> tuple[str, bytes] | None:
        row = await self.db.scalar(
            select(Email).where(Email.id == email_id, self._owner_clause())
        )
        if not row:
            return None
        attachments = _normalize_attachments(row.attachment_meta or [])
        if index < 0 or index >= len(attachments):
            return None
        meta = attachments[index]
        key = meta.get("minio_path") or meta.get("path")
        if not key:
            return None
        content = minio_storage.get_bytes(key)
        if content is None:
            # 懒创建占位文件，保证演示可下载
            minio_storage.ensure_seed_attachments([meta])
            content = minio_storage.get_bytes(key)
        if content is None:
            return None
        return meta.get("name") or key, content
