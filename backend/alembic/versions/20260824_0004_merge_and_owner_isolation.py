"""merge migration heads and add owner isolation

Revision ID: 20260824_0004
Revises: 17f097bb1e2f, 20260818_0003
Create Date: 2026-08-24
"""

from __future__ import annotations

from typing import Sequence
import uuid

from alembic import op
import sqlalchemy as sa

revision: str = "20260824_0004"
down_revision: tuple[str, str] = ("17f097bb1e2f", "20260818_0003")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 兼容已经被旧版启动补丁添加过字段的数据库。
    for table, column in (
        ("emails", "mailbox"),
        ("calendar_events", "account_email"),
        ("oa_flows", "account_email"),
    ):
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS "
            f"{column} VARCHAR(255) NOT NULL DEFAULT ''"
        )
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_{table}_{column} ON {table} ({column})"
        )
    for table in ("emails", "calendar_events", "oa_flows"):
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS "
            "owner_id VARCHAR(36) NOT NULL DEFAULT ''"
        )
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_{table}_owner_id ON {table} (owner_id)"
        )
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("knowledge_bases"):
        op.execute(
            "ALTER TABLE knowledge_bases ADD COLUMN IF NOT EXISTS "
            "category VARCHAR(64) DEFAULT '未分类'"
        )

    # 将旧版按邮箱隔离的数据迁移到与登录一致的稳定 owner_id。
    for table, email_column in (
        ("emails", "mailbox"),
        ("calendar_events", "account_email"),
        ("oa_flows", "account_email"),
    ):
        rows = bind.execute(
            sa.text(
                f"SELECT DISTINCT LOWER(TRIM({email_column})) AS email "
                f"FROM {table} WHERE TRIM({email_column}) <> ''"
            )
        )
        for row in rows:
            email = str(row.email or "").strip().lower()
            if not email:
                continue
            owner_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"aioffice:user:{email}"))
            bind.execute(
                sa.text(
                    f"UPDATE {table} SET owner_id = :owner_id "
                    f"WHERE owner_id = '' AND LOWER(TRIM({email_column})) = :email"
                ),
                {"owner_id": owner_id, "email": email},
            )


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("knowledge_bases"):
        op.execute("ALTER TABLE knowledge_bases DROP COLUMN IF EXISTS category")
    for table in ("oa_flows", "calendar_events", "emails"):
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_owner_id")
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS owner_id")
