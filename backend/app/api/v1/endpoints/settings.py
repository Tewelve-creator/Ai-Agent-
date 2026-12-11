"""系统设置 API。"""

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.auth import get_owner_id, require_perm
from app.services import settings_service
from app.services.settings_service import FeaturePatch

# 关闭自动补斜杠：避免 /settings → 307 Location=http://127.0.0.1:8000/settings/
# 导致浏览器跨源跟随后丢掉 X-Owner-* 鉴权头（表现为重载/拉取配置 401）。
router = APIRouter(redirect_slashes=False)


class UserPrefsPatch(BaseModel):
    theme: str | None = None
    locale: str | None = None
    default_module: str | None = None
    email_notifications: bool | None = None
    compact_sidebar: bool | None = None
    dashboard_refresh_seconds: int | None = Field(default=None, ge=15, le=600)


@router.get("")
@router.get("/")
async def get_settings(_role: str = Depends(require_perm("system:settings"))):
    return {"code": 0, "message": "ok", "data": settings_service.get_system_settings()}


@router.post("/reload")
async def reload_settings(_role: str = Depends(require_perm("system:settings"))):
    data = settings_service.reload_system_settings()
    return {"code": 0, "message": "配置已重新加载", "data": data}


@router.patch("/features")
async def patch_features(body: FeaturePatch, _role: str = Depends(require_perm("system:settings"))):
    patch: dict[str, Any] = body.model_dump(exclude_none=True)
    data = settings_service.update_runtime_features(patch)
    return {"code": 0, "message": "功能开关已更新", "data": data}


@router.get("/user")
async def get_user_settings(owner_id: str = Depends(get_owner_id)):
    return {"code": 0, "message": "ok", "data": settings_service.get_user_settings(owner_id)}


@router.patch("/user")
async def patch_user_settings(
    body: UserPrefsPatch,
    owner_id: str = Depends(get_owner_id),
):
    patch: dict[str, Any] = body.model_dump(exclude_none=True)
    data = settings_service.update_user_settings(owner_id, patch)
    return {"code": 0, "message": "偏好已保存", "data": data}
