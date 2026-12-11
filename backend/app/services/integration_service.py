"""系统集成：连接器目录、健康检测、检测日志、配置指引。"""

from __future__ import annotations

import json
import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services.settings_service import get_effective_feature
from app.services.cache_helper import _get_redis
from app.services.smtp_mail import smtp_configured

_LOG_KEY = "integration:test_logs"
_LOG_LIMIT = 50


def _mask(value: str, visible: int = 4) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    if len(raw) <= visible:
        return "*" * len(raw)
    return raw[:visible] + "*" * min(8, len(raw) - visible)


async def _check_database(db: AsyncSession) -> tuple[str, str, dict[str, Any]]:
    try:
        await db.execute(text("SELECT 1"))
        return "connected", "数据库连接正常", {"dialect": "postgresql"}
    except Exception as exc:  # noqa: BLE001
        return "error", f"数据库不可用：{exc}", {}


def _check_redis() -> tuple[str, str, dict[str, Any]]:
    client = _get_redis()
    if not client:
        settings = get_settings()
        if not (settings.redis_url or "").strip():
            return "unconfigured", "未配置 REDIS_URL", {}
        return "error", "Redis 连接失败", {}
    try:
        client.ping()
        info = {}
        try:
            meta = client.info("server")
            info = {"redis_version": meta.get("redis_version", "")}
        except Exception:  # noqa: BLE001
            pass
        return "connected", "Redis 连接正常", info
    except Exception as exc:  # noqa: BLE001
        return "error", f"Redis 不可用：{exc}", {}


def _check_minio() -> tuple[str, str, dict[str, Any]]:
    settings = get_settings()
    if not settings.minio_access_key or not settings.minio_secret_key:
        return "unconfigured", "未配置 MinIO 凭据", {}
    try:
        from minio import Minio

        client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )
        exists = client.bucket_exists(settings.minio_bucket)
        return "connected", f"存储桶 {settings.minio_bucket} 可访问", {
            "endpoint": settings.minio_endpoint,
            "bucket": settings.minio_bucket,
            "bucket_exists": bool(exists),
        }
    except Exception as exc:  # noqa: BLE001
        return "error", f"MinIO 不可用：{exc}", {}


def _check_llm() -> tuple[str, str, dict[str, Any]]:
    settings = get_settings()
    if not (settings.llm_api_key or "").strip():
        return "unconfigured", "未配置 LLM_API_KEY", {}
    model = settings.llm_model or "未指定模型"
    return "connected", f"已配置 {settings.llm_provider} / {model}", {
        "provider": settings.llm_provider,
        "model": model,
        "base_url": settings.llm_base_url or "默认",
    }


def _check_smtp() -> tuple[str, str, dict[str, Any]]:
    settings = get_settings()
    detail = {"host": settings.smtp_host, "port": settings.smtp_port}
    if smtp_configured():
        return "connected", "SMTP 已配置，可发送验证码邮件", detail
    return "unconfigured", "未配置 SMTP，登录验证码使用演示模式", detail


def _check_playwright() -> tuple[str, str, dict[str, Any]]:
    settings = get_settings()
    enabled = get_effective_feature("browser_use_playwright", settings.browser_use_playwright)
    try:
        from app.services.browser_fetcher import playwright_available

        ok = playwright_available()
    except Exception:  # noqa: BLE001
        ok = False
    detail = {"enabled": enabled, "chromium": ok}
    if enabled and ok:
        return "connected", "Playwright 已启用且 Chromium 可用", detail
    if enabled:
        return "error", "已启用 Playwright 但 Chromium 未安装", detail
    return "unconfigured", "Playwright 未启用（可在系统设置中开启）", detail


def _check_embedding() -> tuple[str, str, dict[str, Any]]:
    settings = get_settings()
    model = (settings.embedding_model or "").strip()
    if model:
        return "connected", f"Embedding 模型：{model}", {"model": model}
    return "unconfigured", "未配置 EMBEDDING_MODEL，RAG 使用哈希向量占位", {"model": ""}


def _check_calendar() -> tuple[str, str, dict[str, Any]]:
    settings = get_settings()
    url = (settings.calendar_api_url or settings.internal_api_base or "").strip()
    if settings.calendar_api_url:
        return "connected", f"独立日历 API：{url}", {"url": url, "mode": "external"}
    return "connected", "使用同源日历模块", {"url": url or "本地", "mode": "local"}


CONNECTORS: list[dict[str, Any]] = [
    {
        "id": "database",
        "name": "PostgreSQL",
        "category": "基础设施",
        "description": "业务数据、会话、知识库向量存储",
        "icon": "database",
        "env_keys": ["DATABASE_URL", "POSTGRES_PASSWORD"],
        "setup_guide": [
            "在 .env 配置 DATABASE_URL（asyncpg）",
            "确保 Docker Postgres 已启动（默认 5433）",
            "启动后端时会自动 CREATE EXTENSION vector",
        ],
    },
    {
        "id": "redis",
        "name": "Redis",
        "category": "基础设施",
        "description": "缓存、验证码、浏览器搜索缓存",
        "icon": "redis",
        "env_keys": ["REDIS_URL", "REDIS_PASSWORD"],
        "setup_guide": [
            "配置 REDIS_URL=redis://:密码@localhost:6381/0",
            "确保 ai-agent-redis 容器运行中",
        ],
    },
    {
        "id": "minio",
        "name": "MinIO",
        "category": "基础设施",
        "description": "文件与文档对象存储",
        "icon": "cloud",
        "env_keys": ["MINIO_ENDPOINT", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY", "MINIO_BUCKET"],
        "setup_guide": [
            "配置 MinIO 端点与 Access/Secret Key",
            "确保桶名与 MINIO_BUCKET 一致",
            "控制台默认 http://localhost:9101",
        ],
    },
    {
        "id": "llm",
        "name": "大语言模型",
        "category": "AI 能力",
        "description": "办公助手、RAG、数据分析等 AI 推理",
        "icon": "robot",
        "env_keys": ["LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY", "LLM_BASE_URL"],
        "setup_guide": [
            "配置 LLM_API_KEY（如 DeepSeek）",
            "设置 LLM_MODEL 与 LLM_BASE_URL",
            "重启后端或在系统设置中「重载配置」",
        ],
    },
    {
        "id": "embedding",
        "name": "Embedding",
        "category": "AI 能力",
        "description": "知识库向量化与语义检索",
        "icon": "vector",
        "env_keys": ["EMBEDDING_MODEL"],
        "setup_guide": [
            "配置 EMBEDDING_MODEL（兼容 OpenAI embedding 接口）",
            "未配置时 RAG 使用哈希向量占位，仅适合演示",
        ],
    },
    {
        "id": "smtp",
        "name": "邮件 SMTP",
        "category": "通知",
        "description": "登录验证码与系统通知发信",
        "icon": "mail",
        "env_keys": ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"],
        "setup_guide": [
            "QQ 邮箱开启 SMTP 并获取授权码",
            "填写 SMTP_USER / SMTP_PASSWORD / SMTP_FROM",
            "未配置时登录页使用演示验证码回显",
        ],
    },
    {
        "id": "playwright",
        "name": "Playwright",
        "category": "浏览器",
        "description": "浏览器 Agent JS 页面抓取",
        "icon": "browser",
        "env_keys": ["BROWSER_USE_PLAYWRIGHT"],
        "setup_guide": [
            "pip install playwright && playwright install chromium",
            "设置 BROWSER_USE_PLAYWRIGHT=true",
            "也可在系统设置中运行时切换开关",
        ],
    },
    {
        "id": "calendar",
        "name": "日历服务",
        "category": "办公",
        "description": "日程同步与会议管理",
        "icon": "calendar",
        "env_keys": ["CALENDAR_API_URL", "INTERNAL_API_BASE"],
        "setup_guide": [
            "默认使用本系统日历模块",
            "如需独立服务，配置 CALENDAR_API_URL",
        ],
    },
]


async def _probe(connector_id: str, db: AsyncSession) -> tuple[str, str, dict[str, Any]]:
    if connector_id == "database":
        return await _check_database(db)
    if connector_id == "redis":
        return _check_redis()
    if connector_id == "minio":
        return _check_minio()
    if connector_id == "llm":
        return _check_llm()
    if connector_id == "smtp":
        return _check_smtp()
    if connector_id == "playwright":
        return _check_playwright()
    if connector_id == "embedding":
        return _check_embedding()
    if connector_id == "calendar":
        return _check_calendar()
    return "error", "未知连接器", {}


def _append_log(entry: dict[str, Any]) -> None:
    client = _get_redis()
    payload = json.dumps(entry, ensure_ascii=False)
    if client:
        try:
            client.lpush(_LOG_KEY, payload)
            client.ltrim(_LOG_KEY, 0, _LOG_LIMIT - 1)
            return
        except Exception:  # noqa: BLE001
            pass
    # memory fallback
    logs = getattr(_append_log, "_mem", [])
    logs.insert(0, entry)
    _append_log._mem = logs[:_LOG_LIMIT]  # type: ignore[attr-defined]


def list_test_logs(limit: int = 20) -> list[dict[str, Any]]:
    client = _get_redis()
    if client:
        try:
            raw_list = client.lrange(_LOG_KEY, 0, max(1, min(limit, _LOG_LIMIT)) - 1)
            return [json.loads(x) for x in raw_list]
        except Exception:  # noqa: BLE001
            pass
    logs = getattr(_append_log, "_mem", [])
    return list(logs)[:limit]


async def list_connectors(db: AsyncSession) -> dict[str, Any]:
    settings = get_settings()
    items: list[dict[str, Any]] = []
    connected = 0
    for meta in CONNECTORS:
        status, message, detail = await _probe(meta["id"], db)
        if status == "connected":
            connected += 1
        items.append(
            {
                **meta,
                "status": status,
                "message": message,
                "detail": detail,
                "checked_at": int(time.time()),
            }
        )
    return {
        "summary": {
            "total": len(items),
            "connected": connected,
            "unconfigured": sum(1 for x in items if x["status"] == "unconfigured"),
            "error": sum(1 for x in items if x["status"] == "error"),
            "app_env": settings.app_env,
            "health_score": round(connected / len(items) * 100, 1) if items else 0,
        },
        "items": items,
        "env_hints": {
            "database_url": _mask(settings.database_url.split("@")[-1] if settings.database_url else ""),
            "redis_url": _mask(settings.redis_url.split("@")[-1] if settings.redis_url else ""),
            "minio_endpoint": settings.minio_endpoint,
            "llm_provider": settings.llm_provider,
            "llm_model": settings.llm_model or "未配置",
        },
        "recent_logs": list_test_logs(8),
    }


async def get_connector(connector_id: str, db: AsyncSession) -> dict[str, Any]:
    meta = next((c for c in CONNECTORS if c["id"] == connector_id), None)
    if not meta:
        raise ValueError("连接器不存在")
    status, message, detail = await _probe(connector_id, db)
    return {
        **meta,
        "status": status,
        "message": message,
        "detail": detail,
        "checked_at": int(time.time()),
        "recent_logs": [x for x in list_test_logs(20) if x.get("id") == connector_id][:5],
    }


async def test_connector(connector_id: str, db: AsyncSession) -> dict[str, Any]:
    meta = next((c for c in CONNECTORS if c["id"] == connector_id), None)
    if not meta:
        raise ValueError("连接器不存在")
    started = time.perf_counter()
    status, message, detail = await _probe(connector_id, db)
    latency_ms = int((time.perf_counter() - started) * 1000)
    result = {
        "id": connector_id,
        "name": meta["name"],
        "status": status,
        "message": message,
        "detail": detail,
        "latency_ms": latency_ms,
        "checked_at": int(time.time()),
    }
    _append_log(result)
    return result


async def test_all_connectors(db: AsyncSession) -> dict[str, Any]:
    results = []
    for meta in CONNECTORS:
        results.append(await test_connector(meta["id"], db))
    return {
        "results": results,
        "passed": sum(1 for r in results if r["status"] == "connected"),
        "total": len(results),
    }
