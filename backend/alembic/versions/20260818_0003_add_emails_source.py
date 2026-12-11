"""add emails.source for demo/upload mode

Revision ID: 20260818_0003
Revises: 20260817_0002
Create Date: 2026-08-18
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260818_0003"
down_revision: Union[str, None] = "20260817_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "emails",
        sa.Column("source", sa.String(length=32), nullable=False, server_default="demo", comment="demo/upload"),
    )
    op.create_index("ix_emails_source", "emails", ["source"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_emails_source", table_name="emails")
    op.drop_column("emails", "source")
