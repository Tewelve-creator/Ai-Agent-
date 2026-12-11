"""complete application schema for all agent modules

Revision ID: 20260824_0005
Revises: 20260824_0004
Create Date: 2026-08-24
"""

from __future__ import annotations

from typing import Sequence

from alembic import op
import sqlalchemy as sa

from app.db.base import Base
import app.models  # noqa: F401

revision: str = "20260824_0005"
down_revision: str | None = "20260824_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """补齐早期分支迁移未覆盖的 Agent 业务表。

    checkfirst 使它同时兼容曾由开发态 create_all 建过表的数据库。
    """
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    # Do not create models owned by later historical revisions.
    tables = [t for t in Base.metadata.sorted_tables
              if not t.name.startswith(("org_", "shared_"))
              and t.name not in {"knowledge_grants", "app_notifications"}]
    Base.metadata.create_all(bind=bind, tables=tables, checkfirst=True)
    inspector = sa.inspect(bind)
    if inspector.has_table("workflows"):
        op.execute(
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS "
            "owner_id VARCHAR(36) NOT NULL DEFAULT ''"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_workflows_owner_id ON workflows (owner_id)"
        )
    if inspector.has_table("task_records"):
        op.execute(
            "ALTER TABLE task_records ADD COLUMN IF NOT EXISTS "
            "owner_id VARCHAR(36) NOT NULL DEFAULT ''"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_task_records_owner_id ON task_records (owner_id)"
        )
    if inspector.has_table("knowledge_bases"):
        op.execute(
            "ALTER TABLE knowledge_bases ADD COLUMN IF NOT EXISTS "
            "category VARCHAR(64) DEFAULT '未分类'"
        )


def downgrade() -> None:
    # 本迁移用于收敛多个历史分支和开发态自动建表。无法可靠判断表是本迁移
    # 创建还是此前已存在，因此降级仅撤销明确新增且可安全移除的 owner 字段。
    bind = op.get_bind()
    if sa.inspect(bind).has_table("workflows"):
        op.execute("DROP INDEX IF EXISTS ix_workflows_owner_id")
        op.execute("ALTER TABLE workflows DROP COLUMN IF EXISTS owner_id")
    if sa.inspect(bind).has_table("task_records"):
        op.execute("DROP INDEX IF EXISTS ix_task_records_owner_id")
        op.execute("ALTER TABLE task_records DROP COLUMN IF EXISTS owner_id")
