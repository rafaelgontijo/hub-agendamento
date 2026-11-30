from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.datastructures import DefaultPlaceholder
from fastapi.responses import JSONResponse
from taskiq import InMemoryBroker
from taskiq.serializers import ORJSONSerializer
from taskiq_redis import RedisStreamBroker

from app.config import Settings
from app.shared.broker import create_broker
from app.shared.db import get_db_session
from app.shared.http_client import get_http_client
from app.shared.redis import get_redis


def test_settings_defaults_and_properties() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.llm_model == "google-gla:gemini-3.5-flash-lite"
    assert settings.whatsapp_graph_base_url == "https://graph.facebook.com/v22.0"
    assert settings.debounce_window_seconds == 3.0
    assert settings.wamid_idempotency_ttl_seconds == 86400


def test_create_broker_selects_backend_by_env() -> None:
    test_broker = create_broker(Settings(_env_file=None, app_env="testing"))  # type: ignore[call-arg]
    assert isinstance(test_broker, InMemoryBroker)

    prod_broker = create_broker(Settings(_env_file=None, app_env="production"))  # type: ignore[call-arg]
    assert isinstance(prod_broker, RedisStreamBroker)
    assert isinstance(prod_broker.serializer, ORJSONSerializer)


def test_app_uses_native_json_response_class(app: FastAPI) -> None:
    default_cls = app.router.default_response_class
    assert isinstance(default_cls, DefaultPlaceholder)
    assert default_cls.value is JSONResponse


async def test_lifespan_initializes_shared_state(app: FastAPI) -> None:
    assert hasattr(app.state, "db_engine")
    assert hasattr(app.state, "session_factory")
    assert hasattr(app.state, "redis")
    assert isinstance(app.state.http_client, httpx2.AsyncClient)

    # Verify dependency wiring against a synthetic request-like scope
    class _DummyRequest:
        def __init__(self, target_app: FastAPI) -> None:
            self.app = target_app

    dummy_request = _DummyRequest(app)
    assert await get_redis(dummy_request) is app.state.redis  # type: ignore[arg-type]
    assert await get_http_client(dummy_request) is app.state.http_client  # type: ignore[arg-type]


async def test_health_check_ok(app: FastAPI, client: httpx2.AsyncClient) -> None:
    mock_session = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.ping.return_value = True

    async def override_db() -> AsyncIterator[AsyncMock]:
        yield mock_session

    async def override_redis() -> AsyncMock:
        return mock_redis

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_redis] = override_redis
    try:
        response = await client.get("/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "services": {"postgres": "ok", "redis": "ok"},
    }
    mock_session.execute.assert_awaited_once()
    mock_redis.ping.assert_awaited_once()


@pytest.mark.parametrize(
    ("pg_fails", "redis_fails", "expected_pg", "expected_redis"),
    [
        (True, False, "error", "ok"),
        (False, True, "ok", "error"),
        (True, True, "error", "error"),
    ],
)
async def test_health_check_degraded(
    app: FastAPI,
    client: httpx2.AsyncClient,
    pg_fails: bool,
    redis_fails: bool,
    expected_pg: str,
    expected_redis: str,
) -> None:
    mock_session = AsyncMock()
    if pg_fails:
        mock_session.execute.side_effect = RuntimeError("db down")

    mock_redis = AsyncMock()
    if redis_fails:
        mock_redis.ping.side_effect = RuntimeError("redis down")
    else:
        mock_redis.ping.return_value = True

    async def override_db() -> AsyncIterator[AsyncMock]:
        yield mock_session

    async def override_redis() -> AsyncMock:
        return mock_redis

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_redis] = override_redis
    try:
        response = await client.get("/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "services": {"postgres": expected_pg, "redis": expected_redis},
    }
