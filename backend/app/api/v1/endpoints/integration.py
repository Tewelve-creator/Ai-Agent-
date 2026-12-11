"""系统集成 API。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.core.auth import require_perm
from app.services import integration_service

router = APIRouter()


@router.get("/")
async def list_connectors(db: AsyncSession = Depends(get_db), owner_id: str = Depends(require_perm("agent:integration"))):
    return {"code": 0, "message": "ok", "data": await integration_service.list_connectors(db)}


@router.get("/logs")
async def test_logs(limit: int = Query(20, ge=1, le=50), owner_id: str = Depends(require_perm("agent:integration"))):
    return {"code": 0, "message": "ok", "data": integration_service.list_test_logs(limit)}


@router.get("/{connector_id}")
async def get_connector(connector_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(require_perm("agent:integration"))):
    try:
        data = await integration_service.get_connector(connector_id, db)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": 0, "message": "ok", "data": data}


@router.post("/test-all")
async def test_all(db: AsyncSession = Depends(get_db), owner_id: str = Depends(require_perm("agent:integration"))):
    data = await integration_service.test_all_connectors(db)
    return {"code": 0, "message": "ok", "data": data}


@router.post("/{connector_id}/test")
async def test_connector(connector_id: str, db: AsyncSession = Depends(get_db), owner_id: str = Depends(require_perm("agent:integration"))):
    try:
        data = await integration_service.test_connector(connector_id, db)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": 0, "message": "ok", "data": data}
