"""OA 办公管理 - SQLAlchemy ORM"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.models.base import Base

JsonType = JSON().with_variant(JSONB(), "postgresql")


class OAFlow(Base):
    __tablename__ = "oa_flows"
    __table_args__ = {"comment": "OA 审批流程表（张博洋模块）"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False, default="", index=True)
    flow_no: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, comment="单号")
    title: Mapped[str] = mapped_column(String(200), nullable=False, comment="流程名称")
    flow_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="leave", comment="leave/reimburse/trip/purchase/contract/seal"
    )
    applicant: Mapped[str] = mapped_column(String(64), nullable=False)
    department: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", index=True, comment="pending/approved/rejected/draft"
    )
    scope: Mapped[str] = mapped_column(
        String(32), nullable=False, default="todo", index=True, comment="todo/mine/done/cc"
    )
    current_node: Mapped[str] = mapped_column(String(64), nullable=False, default="部门经理审批")
    nodes: Mapped[list] = mapped_column(JsonType, nullable=False, default=list, comment="节点进度")
    detail: Mapped[dict] = mapped_column(JsonType, nullable=False, default=dict, comment="表单详情")
    attachments: Mapped[list] = mapped_column(JsonType, nullable=False, default=list)
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    account_email: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", index=True, comment="所属登录邮箱"
    )
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
