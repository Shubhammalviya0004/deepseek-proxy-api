import asyncio
import logging
import uuid
import re
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings
from app.core.exceptions import ProxyError
from app.core.key_store import ProxyKeyStore
from app.core.logging_config import configure_logging
from app.core.rate_limiter import RateLimiter
from app.database.connection import create_database
from app.middleware import RequestMiddleware, error_response
from app.routers import admin, auth, chat, health, user
from app.services.quota_service import recover_expired_reservations
from app.services.alerts import record_alert


def create_app(
    settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        configure_logging(settings.log_level)
        app.state.settings = settings
        app.state.proxy_keys = ProxyKeyStore(settings)
        app.state.engine, app.state.sessions = create_database(settings)
        app.state.reservation_worker_id = uuid.uuid4().hex
        app.state.limiter = RateLimiter()
        app.state.http = httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(
                connect=settings.deepseek_connect_timeout,
                read=settings.deepseek_read_timeout,
                write=settings.deepseek_write_timeout,
                pool=settings.deepseek_pool_timeout,
            ),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
        async def recovery_loop():
            while True:
                await asyncio.sleep(settings.reservation_recovery_interval_seconds)
                try:
                    recovered = await recover_expired_reservations(app.state.sessions)
                    if recovered:
                        await record_alert(app.state.sessions, "reservation_recovered", "warning", "Expired reservation ownership was recovered; provider usage may require reconciliation.")
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logging.getLogger("proxy").error("reservation_recovery_failed")
                    await record_alert(app.state.sessions, "reservation_recovery_failed", "critical", "Reservation recovery failed; check backend logs and database health.")

        recovery_task = asyncio.create_task(recovery_loop())
        try:
            yield
        finally:
            recovery_task.cancel()
            await asyncio.gather(recovery_task, return_exceptions=True)
            await app.state.http.aclose()
            await app.state.engine.dispose()

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        debug=False,
        lifespan=lifespan,
        description="Authenticated DeepSeek text chat proxy. Opaque expiring keys, metadata-only usage, JSON and SSE. Run Alembic migrations before startup.",
    )
    app.add_middleware(RequestMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.frontend_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Retry-After", "X-Response-Origin", "X-Request-ID"],
    )

    @app.exception_handler(ProxyError)
    async def proxy_error(request: Request, exc: ProxyError):
        return error_response(exc, request.state.request_id)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Never echo invalid input, parser contexts, passwords or prompts.
        if request.method == "POST" and (request.url.path == "/api/v1/admin/administrators" or re.fullmatch(r"/api/v1/admin/administrators/\d+/reset", request.url.path)):
            return error_response(ProxyError(422, "INVALID_REQUEST", admin.admin_create_validation_message(exc.errors())), request.state.request_id)
        return error_response(
            ProxyError(
                422,
                "INVALID_REQUEST",
                "Request validation failed. Check the documented fields and limits.",
            ),
            request.state.request_id,
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        return error_response(
            ProxyError(500, "INTERNAL_ERROR", "An internal error occurred."),
            getattr(request.state, "request_id", "unavailable"),
        )

    for router in (auth.router, user.router, chat.router, health.router, admin.router):
        app.include_router(router)
    return app


app = create_app()
