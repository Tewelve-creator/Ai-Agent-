"""add calendar_events and oa_flows tables

Revision ID: 20260817_0002
Revises: 20260817_0001
Create Date: 2026-08-17

说明：日程管理 + OA 审批一期表结构
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260817_0002"
down_revision: Union[str, None] = "20260817_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    json_type = sa.JSON()
    if bind.dialect.name == "postgresql":
        json_type = postgresql.JSONB(astext_type=sa.Text())

    op.create_table(
        "calendar_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("location", sa.String(length=200), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("color", sa.String(length=32), nullable=False),
        sa.Column("participants", sa.String(length=500), nullable=False),
        sa.Column("send_invite", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("related_email_id", sa.Integer(), nullable=True),
        sa.Column("related_oa_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        comment="日程管理业务表（张博洋模块）",
    )
    op.create_index("ix_calendar_events_start_at", "calendar_events", ["start_at"])

    op.create_table(
        "oa_flows",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("flow_no", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("flow_type", sa.String(length=64), nullable=False),
        sa.Column("applicant", sa.String(length=64), nullable=False),
        sa.Column("department", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("current_node", sa.String(length=64), nullable=False),
        sa.Column("nodes", json_type, nullable=False),
        sa.Column("detail", json_type, nullable=False),
        sa.Column("attachments", json_type, nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("flow_no"),
        comment="OA 审批流程表（张博洋模块）",
    )
    op.create_index("ix_oa_flows_status", "oa_flows", ["status"])
    op.create_index("ix_oa_flows_scope", "oa_flows", ["scope"])


def downgrade() -> None:
    op.drop_index("ix_oa_flows_scope", table_name="oa_flows")
    op.drop_index("ix_oa_flows_status", table_name="oa_flows")
    op.drop_table("oa_flows")
    op.drop_index("ix_calendar_events_start_at", table_name="calendar_events")
    op.drop_table("calendar_events")
