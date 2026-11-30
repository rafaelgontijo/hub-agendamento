from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Response, status
from fastapi.responses import ORJSONResponse
from pydantic import BaseModel
from sqlalchemy import text

from app.config import Settings, get_settings
from app.shared.broker import broker
from app.shared.db import DbSession, create_db_engine, create_session_factory
from app.shared.http_client import create_http_client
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


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    resolved_settings = settings or get_settings()

    fastapi_app = FastAPI(
        title="Hub Digital & Chatbot de Agendamento",
        version="0.1.0",
        debug=resolved_settings.app_debug,
        default_response_class=ORJSONResponse,
        lifespan=lifespan,
    )
    fastapi_app.state.settings = resolved_settings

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

    return fastapi_app


app = create_app()
