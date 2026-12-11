"""Org departments: 20260907_0016

Revision ID: 20260907_0016
Revises: 20260907_0015
Create Date: 2026-09-07
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260907_0016"
down_revision: str | None = "20260907_0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "org_departments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        comment="组织部门",
    )
    op.create_index("ix_org_departments_code", "org_departments", ["code"], unique=True)

    op.create_table(
        "org_department_members",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("department_id", sa.String(length=36), nullable=False),
        sa.Column("phone", sa.String(length=11), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("is_manager", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["department_id"], ["org_departments.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("department_id", "phone", name="uq_org_dept_member_dept_phone"),
        comment="部门成员（一人一部门：phone 全局唯一）",
    )
    op.create_index("ix_org_department_members_department_id", "org_department_members", ["department_id"])
    op.create_index("ix_org_department_members_phone", "org_department_members", ["phone"], unique=True)
    op.create_index("ix_org_department_members_owner_id", "org_department_members", ["owner_id"])


def downgrade() -> None:
    op.drop_table("org_department_members")
    op.drop_index("ix_org_departments_code", table_name="org_departments")
    op.drop_table("org_departments")
