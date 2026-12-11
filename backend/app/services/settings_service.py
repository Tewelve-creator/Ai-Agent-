"""系统设置：安全暴露配置 + 用户偏好 + 运行时功能开关。"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from app.core.config import get_settings, reload_settings
from app.services.cache_helper import _get_redis

_USER_PREFS_PREFIX = "settings:user_prefs:"
_FEATURE_OVERRIDE_KEY = "settings:feature_overrides"
_MEMORY_PREFS: dict[str, dict[str, Any]] = {}
_MEMORY_FEATURES: dict[str, bool] = {}

# 仅允许运行时切换的安全开关（不涉及密钥）
RUNTIME_FEATURE_KEYS = ("browser_use_playwright", "auth_demo_echo_code")


class UserPrefs(BaseModel):
    theme: str = "light"
    locale: str = "zh-CN"
    default_module: str = "/home"
    email_notifications: bool = True
    compact_sidebar: bool = False
    dashboard_refresh_seconds: int = Field(default=60, ge=15, le=600)


class FeaturePatch(BaseModel):
    browser_use_playwright: bool | None = None
    auth_demo_echo_code: bool | None = None


def _mask_secret(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    if len(raw) <= 6:
        return "******"
    return raw[:3] + "******" + raw[-2:]


def _load_feature_overrides() -> dict[str, bool]:
    client = _get_redis()
    if client:
        try:
            raw = client.get(_FEATURE_OVERRIDE_KEY)
            if raw:
                data = json.loads(raw)
                if isinstance(data, dict):
                    return {k: bool(v) for k, v in data.items() if k in RUNTIME_FEATURE_KEYS}
        except Exception:  # noqa: BLE001
            pass
    return dict(_MEMORY_FEATURES)


def _save_feature_overrides(data: dict[str, bool]) -> None:
    global _MEMORY_FEATURES
    _MEMORY_FEATURES = dict(data)
    client = _get_redis()
    if client:
        try:
            client.setex(_FEATURE_OVERRIDE_KEY, 86400 * 365, json.dumps(data, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            pass


def get_effective_feature(name: str, default: bool) -> bool:
    overrides = _load_feature_overrides()
    if name in overrides:
        return overrides[name]
    return default


def get_system_settings() -> dict[str, Any]:
    from app.services.aliyun_sms import missing_aliyun_sms_settings

    settings = get_settings()
    overrides = _load_feature_overrides()
    playwright = get_effective_feature("browser_use_playwright", settings.browser_use_playwright)
    demo_code = get_effective_feature("auth_demo_echo_code", settings.auth_demo_echo_code)
    return {
        "app": {
            "name": settings.app_name,
            "env": settings.app_env,
            "frontend_origin": settings.frontend_origin,
            "api_prefix": settings.api_v1_prefix,
        },
        "llm": {
            "provider": settings.llm_provider,
            "model": settings.llm_model or "未配置",
            "base_url": settings.llm_base_url or "默认",
            "api_key_configured": bool((settings.llm_api_key or "").strip()),
            "api_key_hint": _mask_secret(settings.llm_api_key),
            "embedding_model": settings.embedding_model or "未配置（哈希占位）",
            "max_context_chars": settings.llm_max_context_chars,
        },
        "storage": {
            "database_configured": bool((settings.database_url or "").strip()),
            "redis_configured": bool((settings.redis_url or "").strip()),
            "minio_endpoint": settings.minio_endpoint,
            "minio_bucket": settings.minio_bucket,
            "minio_configured": bool(settings.minio_access_key and settings.minio_secret_key),
        },
        "features": {
            "browser_use_playwright": playwright,
            "auth_demo_echo_code": demo_code,
            "smtp_configured": bool(
                settings.smtp_host and settings.smtp_user and settings.smtp_password and settings.smtp_from
            ),
            "sms_configured": not bool(missing_aliyun_sms_settings()),
            "overrides": overrides,
            "runtime_editable": list(RUNTIME_FEATURE_KEYS),
        },
        "smtp": {
            "host": settings.smtp_host,
            "port": settings.smtp_port,
            "from": settings.smtp_from or "未配置",
            "user_hint": _mask_secret(settings.smtp_user),
        },
    }


def update_runtime_features(patch: dict[str, Any]) -> dict[str, Any]:
    current = _load_feature_overrides()
    for key in RUNTIME_FEATURE_KEYS:
        if key in patch and patch[key] is not None:
            current[key] = bool(patch[key])
    _save_feature_overrides(current)

    # 同步到 Settings 缓存对象，使当前进程立即生效
    settings = get_settings()
    if "browser_use_playwright" in current:
        object.__setattr__(settings, "browser_use_playwright", current["browser_use_playwright"])
    if "auth_demo_echo_code" in current:
        object.__setattr__(settings, "auth_demo_echo_code", current["auth_demo_echo_code"])
    return get_system_settings()


def _load_user_prefs(owner_id: str) -> UserPrefs:
    client = _get_redis()
    if client:
        try:
            raw = client.get(_USER_PREFS_PREFIX + owner_id)
            if raw:
                return UserPrefs.model_validate(json.loads(raw))
        except Exception:  # noqa: BLE001
            pass
    cached = _MEMORY_PREFS.get(owner_id)
    if cached:
        return UserPrefs.model_validate(cached)
    return UserPrefs()


def _save_user_prefs(owner_id: str, prefs: UserPrefs) -> None:
    payload = prefs.model_dump()
    _MEMORY_PREFS[owner_id] = payload
    client = _get_redis()
    if client:
        try:
            client.setex(
                _USER_PREFS_PREFIX + owner_id,
                86400 * 30,
                json.dumps(payload, ensure_ascii=False),
            )
        except Exception:  # noqa: BLE001
            pass


def get_user_settings(owner_id: str) -> dict[str, Any]:
    return _load_user_prefs(owner_id).model_dump()


def update_user_settings(owner_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    current = _load_user_prefs(owner_id)
    merged = current.model_dump()
    for key, value in patch.items():
        if key in merged and value is not None:
            merged[key] = value
    prefs = UserPrefs.model_validate(merged)
    _save_user_prefs(owner_id, prefs)
    return prefs.model_dump()


def reload_system_settings() -> dict[str, Any]:
    reload_settings()
    # 短信客户端缓存依赖旧 Settings，重载后必须清空
    try:
        from app.services import aliyun_sms

        aliyun_sms.clear_client_cache()
    except Exception:  # noqa: BLE001
        pass
    # 重载后重新应用运行时覆盖
    overrides = _load_feature_overrides()
    settings = get_settings()
    if "browser_use_playwright" in overrides:
        object.__setattr__(settings, "browser_use_playwright", overrides["browser_use_playwright"])
    if "auth_demo_echo_code" in overrides:
        object.__setattr__(settings, "auth_demo_echo_code", overrides["auth_demo_echo_code"])
    return get_system_settings()
