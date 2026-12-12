"""OA 办公管理 API - Router -> OAService / oa_agent -> Model"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import oa_agent
from app.core.auth import get_demo_role, get_owner_id
from app.db.session import get_db
from app.schemas.common import ApiResponse, TaskResult
from app.schemas.oa import OAAction, OAAiSuggestRequest, OAFlowCreate, OAFlowOut, OAListData
from app.services.oa_service import OAService
from app.services.policy_kb import search_policies
from app.services.realtime_hub import hub

router = APIRouter()


async def _broadcast_oa_changed(action: str, flow_id: int | None = None) -> None:
    """审批单集合发生变化 → 广播给在线连接，前端据此静默刷新列表，无需手动刷新页面。"""
    try:
        await hub.publish_all(
            {"type": "oa_flows_changed", "data": {"action": action, "flow_id": flow_id}}
        )
    except Exception:  # 实时通道异常不影响接口返回
        pass


@router.get("", response_model=ApiResponse[OAListData], summary="审批列表")
async def list_flows(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    scope: str | None = Query("todo", description="todo/mine/done/cc"),
    flow_type: str | None = Query(None),
    status: str | None = Query(None),
    keyword: str | None = Query(None),
    account_email: str | None = Query(None, description="当前登录邮箱，用于隔离 OA"),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    data = await OAService(db, owner_id, role=role).list_flows(
        page=page,
        page_size=page_size,
        scope=scope,
        flow_type=flow_type,
        status=status,
        keyword=keyword,
        account_email=account_email,
    )
    return ApiResponse(data=data)


@router.get("/policies/search", response_model=ApiResponse[list], summary="制度资料查询")
async def search_policy_docs(
    q: str | None = Query(None, description="关键词"),
    flow_type: str | None = Query(None, description="leave/reimburse/..."),
    limit: int = Query(6, ge=1, le=20),
    owner_id: str = Depends(get_owner_id),
):
    """日程/OA 资料查询：本地制度库（RAG 上线后可切换为 /rag/query）。"""
    hits = search_policies(query=q or "", flow_type=flow_type, limit=limit)
    return ApiResponse(data=hits)


@router.get("/{flow_id}", response_model=ApiResponse[OAFlowOut], summary="审批详情")
async def get_flow(
    flow_id: int,
    account_email: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    data = await OAService(db, owner_id, role=role).get_flow(
        flow_id, account_email=account_email
    )
    if not data:
        raise HTTPException(status_code=404, detail="流程不存在")
    return ApiResponse(data=data)


@router.post("", response_model=ApiResponse[OAFlowOut], summary="发起申请")
async def create_flow(
    payload: OAFlowCreate,
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    data = await OAService(db, owner_id, role=role).create_flow(payload)
    await _broadcast_oa_changed("created", getattr(data, "id", None))
    return ApiResponse(message="created", data=data)


@router.post("/{flow_id}/action", response_model=ApiResponse[OAFlowOut], summary="审批操作")
async def act_flow(
    flow_id: int,
    payload: OAAction,
    account_email: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    data = await OAService(db, owner_id, role=role).act_flow(
        flow_id, payload, account_email=account_email
    )
    if not data:
        raise HTTPException(status_code=404, detail="流程不存在")
    await _broadcast_oa_changed(payload.action or "action", getattr(data, "id", flow_id))
    return ApiResponse(message="ok", data=data)


@router.delete("/{flow_id}", response_model=ApiResponse[dict], summary="删除审批单")
async def delete_flow(
    flow_id: int,
    account_email: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    ok = await OAService(db, owner_id, role=role).delete_flow(
        flow_id, account_email=account_email
    )
    if not ok:
        raise HTTPException(status_code=404, detail="流程不存在")
    await _broadcast_oa_changed("deleted", flow_id)
    return ApiResponse(message="deleted", data={"id": flow_id})


@router.post("/{flow_id}/ai-suggest", response_model=TaskResult, summary="AI 审批建议")
async def ai_suggest(
    flow_id: int,
    payload: OAAiSuggestRequest | None = None,
    account_email: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
    role: str = Depends(get_demo_role),
):
    _ = payload  # 预留扩展
    flow = await OAService(db, owner_id, role=role).get_flow(
        flow_id, account_email=account_email
    )
    if not flow:
        raise HTTPException(status_code=404, detail="流程不存在")
    return await oa_agent.suggest_approval(flow.model_dump(mode="json"))
