"""add attendance / biometric tables

Revision ID: 20260906_0008
Revises: 20260825_0007
Create Date: 2026-09-06
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260906_0008"
down_revision: str | None = "20260825_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JsonType = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("attendance_sites"):
        op.create_table(
            "attendance_sites",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False, server_default="HQ"),
            sa.Column("lat", sa.Float(), nullable=False),
            sa.Column("lng", sa.Float(), nullable=False),
            sa.Column("radius_m", sa.Float(), nullable=False, server_default="500"),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            comment="office geofence sites",
        )

    if not inspector.has_table("biometric_profiles"):
        op.create_table(
            "biometric_profiles",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("owner_id", sa.String(36), nullable=False),
            sa.Column("modality", sa.String(32), nullable=False, server_default="face"),
            sa.Column("object_key", sa.String(512), nullable=False, server_default=""),
            sa.Column("feature_object_key", sa.String(512), nullable=False, server_default=""),
            sa.Column("feature_version", sa.String(64), nullable=False, server_default="blockmean-v1"),
            sa.Column("status", sa.String(32), nullable=False, server_default="active"),
            sa.Column("enrolled_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            comment="biometric profiles",
        )
        op.create_index("ix_biometric_profiles_owner_id", "biometric_profiles", ["owner_id"])
        op.create_index("ix_biometric_profiles_status", "biometric_profiles", ["status"])

    if not inspector.has_table("attendance_records"):
        op.create_table(
            "attendance_records",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("owner_id", sa.String(36), nullable=False),
            sa.Column("punch_type", sa.String(8), nullable=False),
            sa.Column("punched_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("lat", sa.Float(), nullable=False),
            sa.Column("lng", sa.Float(), nullable=False),
            sa.Column("distance_m", sa.Float(), nullable=False, server_default="0"),
            sa.Column("site_id", sa.String(36), nullable=True),
            sa.Column("face_score", sa.Float(), nullable=True),
            sa.Column("face_object_key", sa.String(512), nullable=False, server_default=""),
            sa.Column("liveness_ok", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("client", sa.String(64), nullable=False, server_default="miniprogram"),
            sa.Column("device_info", JsonType, nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            comment="successful attendance records",
        )
        op.create_index("ix_attendance_records_owner_id", "attendance_records", ["owner_id"])
        op.create_index("ix_attendance_records_punch_type", "attendance_records", ["punch_type"])
        op.create_index("ix_attendance_records_punched_at", "attendance_records", ["punched_at"])

    if not inspector.has_table("attendance_events"):
        op.create_table(
            "attendance_events",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("owner_id", sa.String(36), nullable=False),
            sa.Column("event_type", sa.String(64), nullable=False),
            sa.Column("punch_type", sa.String(8), nullable=False, server_default=""),
            sa.Column("lat", sa.Float(), nullable=True),
            sa.Column("lng", sa.Float(), nullable=True),
            sa.Column("distance_m", sa.Float(), nullable=True),
            sa.Column("face_score", sa.Float(), nullable=True),
            sa.Column("threshold", sa.Float(), nullable=True),
            sa.Column("detail", JsonType, nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("device_info", JsonType, nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            comment="attendance failure events",
        )
        op.create_index("ix_attendance_events_owner_id", "attendance_events", ["owner_id"])
        op.create_index("ix_attendance_events_event_type", "attendance_events", ["event_type"])
        op.create_index("ix_attendance_events_created_at", "attendance_events", ["created_at"])

    if not inspector.has_table("attendance_audit_logs"):
        op.create_table(
            "attendance_audit_logs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("owner_id", sa.String(36), nullable=False),
            sa.Column("action", sa.String(32), nullable=False),
            sa.Column("outcome", sa.String(16), nullable=False),
            sa.Column("reason_code", sa.String(64), nullable=False, server_default=""),
            sa.Column("reason_message", sa.Text(), nullable=False, server_default=""),
            sa.Column("geo_distance_m", sa.Float(), nullable=True),
            sa.Column("face_score", sa.Float(), nullable=True),
            sa.Column("threshold", sa.Float(), nullable=True),
            sa.Column("request_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("payload_snapshot", JsonType, nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            comment="attendance audit logs",
        )
        op.create_index("ix_attendance_audit_logs_owner_id", "attendance_audit_logs", ["owner_id"])
        op.create_index("ix_attendance_audit_logs_action", "attendance_audit_logs", ["action"])
        op.create_index("ix_attendance_audit_logs_outcome", "attendance_audit_logs", ["outcome"])
        op.create_index("ix_attendance_audit_logs_created_at", "attendance_audit_logs", ["created_at"])

    op.execute(
        """
        INSERT INTO attendance_sites (id, name, lat, lng, radius_m, enabled)
        VALUES (
          '00000000-0000-4000-8000-000000000001',
          '保定理工学院东院',
          38.818143,
          115.484621,
          800,
          true
        )
        ON CONFLICT (id) DO NOTHING
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in (
        "attendance_audit_logs",
        "attendance_events",
        "attendance_records",
        "biometric_profiles",
        "attendance_sites",
    ):
        if inspector.has_table(table):
            op.drop_table(table)
