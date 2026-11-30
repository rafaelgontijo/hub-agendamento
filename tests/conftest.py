import os
from collections.abc import AsyncIterator

import httpx2
import pytest
from fastapi import FastAPI

os.environ.setdefault("APP_ENV", "testing")

from app.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    """Provide isolated test settings without relying on external `.env`."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        app_debug=True,
        database_url="postgresql+asyncpg://postgres:postgres@localhost:5432/hub_agendamento_test",
        redis_url="redis://localhost:6379/15",
    )


@pytest.fixture
async def app(test_settings: Settings) -> AsyncIterator[FastAPI]:
    """Provide a FastAPI application instance with managed lifespan."""
    fastapi_app = create_app(settings=test_settings)
    async with fastapi_app.router.lifespan_context(fastapi_app):
        yield fastapi_app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx2.AsyncClient]:
    """Provide an async httpx2 client bound to the ASGI app."""
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as async_client:
        yield async_client
