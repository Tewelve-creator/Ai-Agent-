"""站内通知：服务端产生、按角色/接收人分发，前端轮询实现准实时。"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AppNotification(Base):
    __tablename__ = "app_notifications"
    __table_args__ = {"comment": "站内通知表（OA 审批流转等事件产生）"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 接收人：owner_id（精确）；为空则表示按角色广播
    recipient_owner_id: Mapped[str] = mapped_column(
        String(36), nullable=False, default="", index=True, comment="接收人 owner_id，空=按角色"
    )
    # 接收角色：dept_manager/hr/finance/admin/employee 或 *（全部）
    recipient_role: Mapped[str] = mapped_column(
        String(32), nullable=False, default="*", index=True, comment="接收角色"
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="oa", comment="oa/system/ppt/upload/share/chat/workflow"
    )
    link: Mapped[str] = mapped_column(String(200), nullable=False, default="", comment="点击跳转路由")
    flow_id: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="关联审批单 id")
    # 已读：按接收人维度，简化为布尔（演示环境按 owner+role 领取后写回）
    read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
