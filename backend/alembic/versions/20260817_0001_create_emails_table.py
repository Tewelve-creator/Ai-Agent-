"""create emails table for email agent

Revision ID: 20260817_0001
Revises:
Create Date: 2026-08-17

说明：
- 本迁移创建邮件 Agent 一期业务表 `emails`
- attachment_meta 使用 JSON/JSONB 存储附件元数据（文件本体在 MinIO）
- 可执行：alembic upgrade head
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "20260817_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ### 创建邮件表 ###
    bind = op.get_bind()
    json_type = sa.JSON()
    if bind.dialect.name == "postgresql":
        json_type = postgresql.JSONB(astext_type=sa.Text())

    op.create_table(
        "emails",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("subject", sa.String(length=500), nullable=False, comment="邮件标题"),
        sa.Column("sender", sa.String(length=255), nullable=False, comment="发件人"),
        sa.Column("recipients", sa.String(length=1000), nullable=False, comment="收件人"),
        sa.Column("body", sa.Text(), nullable=False, comment="邮件正文"),
        sa.Column("status", sa.String(length=32), nullable=False, comment="unread/read/archived"),
        sa.Column("folder", sa.String(length=64), nullable=False, comment="归属文件夹"),
        sa.Column("is_starred", sa.Boolean(), nullable=False, comment="是否星标"),
        sa.Column("category", sa.String(length=64), nullable=False, comment="标签分类"),
        sa.Column("is_external", sa.Boolean(), nullable=False, comment="是否外部邮件"),
        sa.Column("snippet", sa.String(length=500), nullable=False, comment="列表摘要"),
        sa.Column("attachment_meta", json_type, nullable=False, comment="附件元数据 JSON 数组"),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, comment="接收时间"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False, comment="创建时间"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False, comment="更新时间"),
        sa.PrimaryKeyConstraint("id"),
        comment="邮件 Agent 业务表（张博洋模块）",
    )
    op.create_index("ix_emails_status", "emails", ["status"], unique=False)
    op.create_index("ix_emails_folder", "emails", ["folder"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_emails_folder", table_name="emails")
    op.drop_index("ix_emails_status", table_name="emails")
    op.drop_table("emails")
