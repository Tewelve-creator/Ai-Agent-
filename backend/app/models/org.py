"""组织部门 / 成员归属（考勤团队今日过滤）。"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _uuid() -> str:
    return str(uuid4())


class OrgDepartment(Base):
    __tablename__ = "org_departments"
    __table_args__ = {"comment": "组织部门"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrgDepartmentMember(Base):
    __tablename__ = "org_department_members"
    __table_args__ = (
        UniqueConstraint("department_id", "phone", name="uq_org_dept_member_dept_phone"),
        {"comment": "部门成员（一人一部门：phone 全局唯一）"},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    department_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("org_departments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    phone: Mapped[str] = mapped_column(String(11), nullable=False, unique=True, index=True)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    is_manager: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
