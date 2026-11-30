import os
import uuid
from collections.abc import AsyncIterator

import httpx2
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.main import create_app
from app.modules.auth.domain.models import User
from app.modules.tenants.domain.models import Tenant
from app.scripts.seed_super_admin import seed_super_admin
from app.shared.db import Base, create_db_engine, create_session_factory
from app.shared.security import hash_password

INTEGRATION_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/hub_agendamento",
)
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "redis://localhost:6379/15")


@pytest.fixture
async def pg_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_db_engine(INTEGRATION_DB_URL, pool_size=5, max_overflow=5)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL unavailable: {exc}")

    try:
        yield engine
    finally:
        await engine.dispose()


async def test_httponly_cookie_login_refresh_rotation_and_logout(
    pg_engine: AsyncEngine,
) -> None:
    factory = create_session_factory(pg_engine)
    email = f"cookie-owner-{uuid.uuid4().hex[:6]}@example.com"

    async with factory() as session:
        tenant = Tenant(name="Barbearia Cookie", slug=f"cookie-{uuid.uuid4().hex[:6]}")
        session.add(tenant)
        await session.flush()
        user = User(
            tenant_id=tenant.id,
            email=email,
            full_name="Dono Cookie",
            password_hash=hash_password("SecurePass123"),
            role="owner",
        )
        session.add(user)
        await session.commit()
        tenant_id = tenant.id

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        database_url=INTEGRATION_DB_URL,
        redis_url=TEST_REDIS_URL,
    )
    fastapi_app = create_app(settings=settings)
    async with fastapi_app.router.lifespan_context(fastapi_app):
        transport = httpx2.ASGITransport(app=fastapi_app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Login issues HttpOnly access & refresh cookies
            login_resp = await client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": "SecurePass123"},
            )
            assert login_resp.status_code == 200
            set_cookie_headers = login_resp.headers.get_list("set-cookie")
            assert any(
                "hub_access_token=" in h and "HttpOnly" in h and "SameSite=lax" in h
                for h in set_cookie_headers
            )
            assert any("hub_refresh_token=" in h and "HttpOnly" in h for h in set_cookie_headers)

            first_refresh_cookie = client.cookies.get("hub_refresh_token")
            assert first_refresh_cookie is not None

            # 2. /auth/me works purely via HttpOnly cookie (no Authorization header)
            me_resp = await client.get("/api/v1/auth/me")
            assert me_resp.status_code == 200
            me_data = me_resp.json()
            assert me_data["email"] == email
            assert me_data["role"] == "owner"
            assert me_data["tenant_id"] == str(tenant_id)
            assert me_data["tenant_name"] == "Barbearia Cookie"

            # 3. /auth/refresh rotates the refresh token in Redis
            refresh_resp = await client.post("/api/v1/auth/refresh")
            assert refresh_resp.status_code == 200
            rotated_refresh_cookie = client.cookies.get("hub_refresh_token")
            assert rotated_refresh_cookie is not None
            assert rotated_refresh_cookie != first_refresh_cookie

            # 4. Replaying the old rotated refresh token fails with 401
            client.cookies.set("hub_refresh_token", first_refresh_cookie)
            replay_resp = await client.post("/api/v1/auth/refresh")
            assert replay_resp.status_code == 401

            # 5. Logout revokes current refresh token and clears cookies
            client.cookies.set("hub_refresh_token", rotated_refresh_cookie)
            logout_resp = await client.post("/api/v1/auth/logout")
            assert logout_resp.status_code == 200

            client.cookies.set("hub_refresh_token", rotated_refresh_cookie)
            after_logout_refresh = await client.post("/api/v1/auth/refresh")
            assert after_logout_refresh.status_code == 401


async def test_suspended_tenant_blocked_and_super_admin_seed_idempotent(
    pg_engine: AsyncEngine,
) -> None:
    admin_email = f"super-{uuid.uuid4().hex[:6]}@hub.local"
    first = await seed_super_admin(
        email=admin_email,
        password="SuperPassword123",
        full_name="Root Admin",
        database_url=INTEGRATION_DB_URL,
    )
    second = await seed_super_admin(
        email=admin_email,
        password="SuperPassword123",
        full_name="Root Admin",
        database_url=INTEGRATION_DB_URL,
    )
    assert first.id == second.id
    assert first.role == "super_admin"
    assert first.tenant_id is None
    assert first.id.version == 7

    factory = create_session_factory(pg_engine)
    suspended_email = f"susp-{uuid.uuid4().hex[:6]}@example.com"
    async with factory() as session:
        suspended_tenant = Tenant(
            name="Loja Suspensa",
            slug=f"susp-{uuid.uuid4().hex[:6]}",
            is_active=False,
        )
        session.add(suspended_tenant)
        await session.flush()
        session.add(
            User(
                tenant_id=suspended_tenant.id,
                email=suspended_email,
                full_name="Dono Suspenso",
                password_hash=hash_password("Pass123456"),
                role="owner",
            )
        )
        await session.commit()

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        database_url=INTEGRATION_DB_URL,
        redis_url=TEST_REDIS_URL,
    )
    fastapi_app = create_app(settings=settings)
    async with fastapi_app.router.lifespan_context(fastapi_app):
        transport = httpx2.ASGITransport(app=fastapi_app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Suspended tenant cannot log in
            susp_login = await client.post(
                "/api/v1/auth/login",
                json={"email": suspended_email, "password": "Pass123456"},
            )
            assert susp_login.status_code == 403

            # Super admin logs in cleanly, sees null tenant_id, and is blocked from tenant routes
            admin_login = await client.post(
                "/api/v1/auth/login",
                json={"email": admin_email, "password": "SuperPassword123"},
            )
            assert admin_login.status_code == 200
            assert admin_login.json()["user"]["role"] == "super_admin"
            assert admin_login.json()["user"]["tenant_id"] is None

            # Tenant-scoped route rejects super_admin (403)
            tenant_only = await client.get("/api/v1/tenants/me")
            assert tenant_only.status_code == 403
