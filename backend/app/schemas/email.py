"""邮件 Agent - Pydantic Schema（请求/响应）"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


EmailStatus = Literal["unread", "read", "archived"]
EmailFolder = Literal["inbox", "starred", "sent", "drafts", "trash", "spam", "archived"]
EmailSource = Literal["demo", "upload", "system"]


class AttachmentMeta(BaseModel):
    """附件元数据：文件本体存 MinIO，库中仅存索引信息。"""

    name: str = Field(..., description="附件文件名")
    size: str = Field(..., description="可读文件大小，如 1.2 MB")
    path: str | None = Field(None, description="逻辑路径/对象键")
    minio_path: str | None = Field(None, description="MinIO object key")


class EmailCreate(BaseModel):
    """新增邮件（导入演示/测试数据）"""

    subject: str
    sender: str
    recipients: str = "admin@aiagent.com"
    body: str = ""
    status: EmailStatus = "unread"
    folder: EmailFolder = "inbox"
    is_starred: bool = False
    category: str = ""
    is_external: bool = False
    snippet: str | None = None
    attachment_meta: list[AttachmentMeta] = Field(default_factory=list)
    received_at: datetime | None = None
    source: EmailSource = "upload"
    mailbox: str = Field("", description="所属登录邮箱账号")


class EmailUpdate(BaseModel):
    """更新邮件状态：已读/未读、星标、归档、移动文件夹；也可更新正文/主题（工作流审核落库）"""

    status: EmailStatus | None = None
    is_starred: bool | None = None
    folder: EmailFolder | None = None
    category: str | None = None
    subject: str | None = None
    body: str | None = None
    snippet: str | None = None


class EmailListItem(BaseModel):
    id: int
    subject: str
    sender: str
    recipients: str
    snippet: str
    status: str
    folder: str
    is_starred: bool
    category: str
    is_external: bool
    has_attachment: bool
    source: str = "demo"
    received_at: datetime

    model_config = {"from_attributes": True}


class EmailDetail(EmailListItem):
    body: str
    attachment_meta: list[AttachmentMeta] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class EmailListData(BaseModel):
    items: list[EmailListItem]
    total: int
    page: int
    page_size: int
    folder_counts: dict[str, int]
    category_counts: dict[str, int]
    unread_total: int
    storage: dict[str, float]
    account: dict[str, str]
    source: str = "demo"


class EmailImportFailedItem(BaseModel):
    filename: str
    error: str


class EmailImportData(BaseModel):
    imported: list[EmailDetail] = Field(default_factory=list)
    failed: list[EmailImportFailedItem] = Field(default_factory=list)
