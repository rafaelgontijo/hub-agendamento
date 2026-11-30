from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text

from app.channels.base import ChannelRegistry
from app.channels.whatsapp.adapter import WhatsAppChannelAdapter
from app.channels.whatsapp.client import WhatsAppCloudClient
from app.channels.whatsapp.router import whatsapp_router
from app.config import Settings, get_settings
from app.modules.auth.router import auth_router
from app.modules.catalog.router import catalog_router
from app.modules.conversation.router import conversation_router
from app.modules.scheduling.router import scheduling_router
from app.modules.tenants.admin_router import admin_router
from app.modules.tenants.router import tenants_router
from app.shared.broker import broker
from app.shared.db import DbSession, create_db_engine, create_session_factory
from app.shared.http_client import create_http_client
from app.shared.models import (
    BusinessRuleError,
    ConflictError,
    DomainError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.shared.redis import RedisClient, create_redis_client


class HealthServices(BaseModel):
    postgres: Literal["ok", "error"]
    redis: Literal["ok", "error"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    services: HealthServices


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Manage shared async infrastructure across API requests and Taskiq workers."""
    settings: Settings = app.state.settings

    db_engine = create_db_engine(
        settings.database_url,
        echo=settings.app_debug,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )
    session_factory = create_session_factory(db_engine)
    redis_client = create_redis_client(settings.redis_url)
    http_client = create_http_client(timeout_seconds=settings.http_timeout_seconds)

    app.state.db_engine = db_engine
    app.state.session_factory = session_factory
    app.state.redis = redis_client
    app.state.http_client = http_client

    registry = ChannelRegistry()
    whatsapp_client = WhatsAppCloudClient(
        http_client,
        graph_base_url=settings.whatsapp_graph_base_url,
    )
    registry.register(WhatsAppChannelAdapter(whatsapp_client))
    app.state.channel_registry = registry

    should_manage_broker = not broker.is_worker_process and not settings.is_testing
    if should_manage_broker:
        await broker.startup()

    try:
        yield
    finally:
        if should_manage_broker:
            await broker.shutdown()
        await http_client.aclose()
        await redis_client.aclose()
        await db_engine.dispose()


def _domain_error_status(exc: DomainError) -> int:
    if isinstance(exc, NotFoundError):
        return status.HTTP_404_NOT_FOUND
    if isinstance(exc, ConflictError):
        return status.HTTP_409_CONFLICT
    if isinstance(exc, UnauthorizedError):
        return status.HTTP_401_UNAUTHORIZED
    if isinstance(exc, ForbiddenError):
        return status.HTTP_403_FORBIDDEN
    if isinstance(exc, BusinessRuleError):
        return status.HTTP_422_UNPROCESSABLE_CONTENT
    return status.HTTP_400_BAD_REQUEST


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    resolved_settings = settings or get_settings()

    fastapi_app = FastAPI(
        title="Hub Digital & Chatbot de Agendamento",
        version="0.1.0",
        debug=resolved_settings.app_debug,
        lifespan=lifespan,
    )
    fastapi_app.state.settings = resolved_settings
    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @fastapi_app.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=_domain_error_status(exc),
            content={"detail": exc.message, "code": exc.code},
        )

    @fastapi_app.get(
        "/health",
        response_model=HealthResponse,
        tags=["infra"],
    )
    async def health_check(
        response: Response,
        db: DbSession,
        redis: RedisClient,
    ) -> HealthResponse:
        postgres_status: Literal["ok", "error"] = "ok"
        redis_status: Literal["ok", "error"] = "ok"

        try:
            await db.execute(text("SELECT 1"))
        except Exception:
            postgres_status = "error"

        try:
            pong = await redis.ping()  # type: ignore[misc]
            if not pong:
                redis_status = "error"
        except Exception:
            redis_status = "error"

        overall: Literal["ok", "degraded"] = (
            "ok" if postgres_status == "ok" and redis_status == "ok" else "degraded"
        )
        response.status_code = (
            status.HTTP_200_OK if overall == "ok" else status.HTTP_503_SERVICE_UNAVAILABLE
        )
        return HealthResponse(
            status=overall,
            services=HealthServices(postgres=postgres_status, redis=redis_status),
        )

    fastapi_app.include_router(auth_router, prefix="/api/v1")
    fastapi_app.include_router(admin_router, prefix="/api/v1")
    fastapi_app.include_router(tenants_router, prefix="/api/v1")
    fastapi_app.include_router(catalog_router, prefix="/api/v1")
    fastapi_app.include_router(scheduling_router, prefix="/api/v1")
    fastapi_app.include_router(conversation_router, prefix="/api/v1")
    fastapi_app.include_router(whatsapp_router)

    return fastapi_app


app = create_app()
