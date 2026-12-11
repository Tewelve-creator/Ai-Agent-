"""FastAPI 应用入口。

安全增强（H-04 / H-06 / M-01 / L-01）：
- CORS 收敛到显式方法/头白名单（H-04）
- 增加 SecurityHeadersMiddleware：CSP / X-Frame-Options / HSTS / nosniff / Referrer-Policy（H-06）
- 生产环境关闭 docs/redoc/openapi（M-01）
- 启动异常改用 logger.exception 替代 print（L-01）
"""
import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings, settings
from app.db import session as db_session
from app.services.calendar_service import CalendarService
from app.services.browser_fetcher import close_browser_runtime
from app.services.email_service import EmailService
from app.services.oa_service import OAService
from app.services.rag_service import resume_pending_ingestions

logger = logging.getLogger("app.main")


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """注入标准安全响应头（纵深防御层）。"""

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-Id") or uuid4().hex[:12]
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Strict-Transport-Security"] = (
            "max-age=63072000; includeSubDomains"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; "
            "font-src 'self' data:; "
            "frame-ancestors 'none'"
        )
        return response


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 启动时刷新配置缓存，确保 .env 变更生效
    get_settings.cache_clear()
    _app.state.startup_status = "starting"
    _app.state.startup_error = None
    try:
        await db_session.init_db()
        async with db_session.get_session_factory()() as session:
            await EmailService(session).ensure_seed()
            await CalendarService(session).ensure_seed()
            await OAService(session).ensure_seed()
        resumed = await resume_pending_ingestions()
        if resumed:
            logger.info("已恢复 %s 个 RAG 入库任务", resumed)
        from app.services import account_service

        seeded = account_service.ensure_phone_seed_users()
        if seeded:
            logger.info("已初始化 %s 个手机号演示账号", seeded)
        from app.services import calendar_video_signal as video_signal

        await video_signal.start_signal_runtime()
        _app.state.startup_status = "ready"
    except Exception as exc:  # pragma: no cover - boot resilience
        _app.state.startup_status = "degraded"
        _app.state.startup_error = type(exc).__name__
        logger.exception("startup init failed: %s", exc)
        if settings.app_env == "production":
            raise
    try:
        yield
    finally:
        try:
            from app.services import calendar_video_signal as video_signal

            await video_signal.stop_signal_runtime()
        except Exception:  # noqa: BLE001
            logger.debug("video signal shutdown skipped", exc_info=True)
        await close_browser_runtime()


is_prod = settings.app_env == "production"

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    docs_url=None if is_prod else "/docs",
    redoc_url=None if is_prod else "/redoc",
    openapi_url=None if is_prod else "/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(SecurityHeadersMiddleware)

_cors_origins = {
    settings.frontend_origin,
    "http://localhost:5173",
    "http://127.0.0.1:5173",
}
if settings.frontend_origin.startswith("http://localhost:"):
    _cors_origins.add(settings.frontend_origin.replace("localhost", "127.0.0.1"))
elif settings.frontend_origin.startswith("http://127.0.0.1:"):
    _cors_origins.add(settings.frontend_origin.replace("127.0.0.1", "localhost"))

_cors_kwargs: dict = {
    "allow_credentials": True,
    "allow_methods": ["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    "allow_headers": [
        "Authorization",
        "Content-Type",
        "X-Owner-Id",
        "X-Owner-Ticket",
        "X-Demo-Role",
        "X-Share-Token",
        "X-Request-Id",
    ],
    "max_age": 600,
}
if is_prod:
    app.add_middleware(CORSMiddleware, allow_origins=list(_cors_origins), **_cors_kwargs)
else:
    # 开发态：localhost 任意端口 + 局域网 HTTPS（同学用发起方 IP:5173 入会）
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(_cors_origins),
        allow_origin_regex=(
            r"https?://("
            r"localhost|127\.0\.0\.1|"
            r"192\.168\.\d{1,3}\.\d{1,3}|"
            r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
            r"172\.(1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}"
            r")(:\d+)?"
        ),
        **_cors_kwargs,
    )

app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/")
async def root():
    return {"name": settings.app_name, "docs": None if is_prod else "/docs"}
