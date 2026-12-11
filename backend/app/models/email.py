"""
邮件 Agent - SQLAlchemy ORM 模型

字段约定（一期）：
- status: unread / read / archived
- folder: inbox / sent / drafts / trash / spam / archived
- attachment_meta: JSON 数组，元素含 name / size / path / minio_path
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.models.base import Base

# SQLite 使用通用 JSON；PostgreSQL 使用 JSONB 便于后续查询
JsonType = JSON().with_variant(JSONB(), "postgresql")


class Email(Base):
    __tablename__ = "emails"
    __table_args__ = {"comment": "邮件 Agent 业务表（张博洋模块）"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主键")
    owner_id: Mapped[str] = mapped_column(
        String(36), nullable=False, default="", index=True, comment="资源所有者"
    )
    subject: Mapped[str] = mapped_column(String(500), nullable=False, comment="邮件标题")
    sender: Mapped[str] = mapped_column(String(255), nullable=False, comment="发件人")
    recipients: Mapped[str] = mapped_column(String(1000), nullable=False, default="", comment="收件人")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="", comment="邮件正文")
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unread", index=True, comment="unread/read/archived"
    )
    folder: Mapped[str] = mapped_column(
        String(64), nullable=False, default="inbox", index=True, comment="归属文件夹"
    )
    is_starred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="是否星标")
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="", comment="标签分类")
    is_external: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="是否外部邮件")
    snippet: Mapped[str] = mapped_column(String(500), nullable=False, default="", comment="列表摘要")
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="demo", index=True, comment="demo=演示种子 / upload=真实.eml导入"
    )
    mailbox: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="",
        index=True,
        comment="所属邮箱账号（登录邮箱），空=未绑定",
    )
    attachment_meta: Mapped[list] = mapped_column(
        JsonType, nullable=False, default=list, comment="附件元数据 JSON 数组"
    )
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="接收时间")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        comment="更新时间",
    )
