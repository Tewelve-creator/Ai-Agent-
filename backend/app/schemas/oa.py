"""OA 办公管理 - Pydantic Schema"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

FlowType = Literal["leave", "reimburse", "trip", "purchase", "contract", "seal"]
FlowStatus = Literal["pending", "approved", "rejected", "draft"]
FlowScope = Literal["todo", "mine", "done", "cc"]


class OAFlowCreate(BaseModel):
    title: str
    flow_type: FlowType = "leave"
    applicant: str = "管理员"
    department: str = "产品研发部"
    content: str = ""
    detail: dict[str, Any] = Field(default_factory=dict)
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    scope: FlowScope = "mine"
    status: FlowStatus = "pending"
    account_email: str = Field("", description="所属登录邮箱")


class OAAction(BaseModel):
    action: Literal["approve", "reject", "transfer"] = "approve"
    comment: str = ""
    transfer_to: str = Field("", description="转交对象（姓名/角色），仅 transfer 时有效")


class OAFlowOut(BaseModel):
    id: int
    flow_no: str
    title: str
    flow_type: str
    applicant: str
    department: str
    content: str
    status: str
    scope: str
    current_node: str
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    detail: dict[str, Any] = Field(default_factory=dict)
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    comment: str = ""
    account_email: str = ""
    submitted_at: datetime
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class OAListData(BaseModel):
    items: list[OAFlowOut]
    total: int
    page: int
    page_size: int
    counts: dict[str, int] = Field(default_factory=dict)


class OAAiSuggestRequest(BaseModel):
    """预留扩展字段；当前按流程详情生成建议。"""

    include_policy_hint: bool = True
