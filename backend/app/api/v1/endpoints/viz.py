"""数据可视化 API。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_owner_id, require_perm
from app.db.session import get_db
from app.services import viz_service
from app.services.viz_service import DashboardCreate, DashboardUpdate

router = APIRouter(dependencies=[Depends(require_perm("system:viz"))])


@router.get("/overview")
async def viz_overview(
    days: int = Query(7, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    owner_id: str = Depends(get_owner_id),
):
    data = await viz_service.get_overview(db, owner_id, days)
    return {"code": 0, "message": "ok", "data": data}


@router.get("/sources")
async def viz_sources():
    return {"code": 0, "message": "ok", "data": viz_service.list_data_sources()}


@router.get("/dashboards")
async def list_dashboards(owner_id: str = Depends(get_owner_id)):
    return {"code": 0, "message": "ok", "data": viz_service.list_dashboards(owner_id)}


@router.post("/dashboards")
async def create_dashboard(body: DashboardCreate, owner_id: str = Depends(get_owner_id)):
    data = viz_service.create_dashboard(owner_id, body)
    return {"code": 0, "message": "看板已创建", "data": data}


@router.patch("/dashboards/{dashboard_id}")
async def update_dashboard(
    dashboard_id: str,
    body: DashboardUpdate,
    owner_id: str = Depends(get_owner_id),
):
    try:
        data = viz_service.update_dashboard(owner_id, dashboard_id, body)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": 0, "message": "看板已更新", "data": data}


@router.delete("/dashboards/{dashboard_id}")
async def delete_dashboard(dashboard_id: str, owner_id: str = Depends(get_owner_id)):
    try:
        viz_service.delete_dashboard(owner_id, dashboard_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": 0, "message": "看板已删除", "data": None}
