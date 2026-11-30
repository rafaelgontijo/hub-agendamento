import os
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx2
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.main import create_app
from app.scripts.seed_super_admin import seed_super_admin
from app.shared.db import Base, create_db_engine

INTEGRATION_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/hub_agendamento",
)
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "redis://localhost:6379/15")
TZ = ZoneInfo("America/Sao_Paulo")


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


async def test_admin_onboarding_quotas_walkin_blocks_and_handoffs(
    pg_engine: AsyncEngine,
) -> None:
    _ = pg_engine
    admin_email = f"super-e2e-{uuid.uuid4().hex[:6]}@hub.local"
    await seed_super_admin(
        email=admin_email,
        password="AdminPassword123",
        full_name="Super Admin E2E",
        database_url=INTEGRATION_DB_URL,
    )

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        database_url=INTEGRATION_DB_URL,
        redis_url=TEST_REDIS_URL,
    )
    fastapi_app = create_app(settings=settings)

    async with fastapi_app.router.lifespan_context(fastapi_app):
        transport = httpx2.ASGITransport(app=fastapi_app)
        async with (
            httpx2.AsyncClient(transport=transport, base_url="http://testserver") as admin_client,
            httpx2.AsyncClient(transport=transport, base_url="http://testserver") as owner_client,
        ):
            # 1. Super Admin logs in via HttpOnly cookies
            admin_login = await admin_client.post(
                "/api/v1/auth/login",
                json={"email": admin_email, "password": "AdminPassword123"},
            )
            assert admin_login.status_code == 200

            # 2. Super Admin creates a new establishment + owner with tight plan quotas
            slug = f"barber-e2e-{uuid.uuid4().hex[:6]}"
            owner_email = f"owner-{uuid.uuid4().hex[:6]}@barber.com"
            create_resp = await admin_client.post(
                "/api/v1/admin/tenants",
                json={
                    "name": "Barbearia Central",
                    "slug": slug,
                    "business_type": "barbershop",
                    "plan": "starter",
                    "max_professionals": 1,
                    "max_monthly_appointments": 1,
                    "owner_full_name": "Carlos Dono",
                    "owner_email": owner_email,
                    "owner_password": "OwnerPassword123",
                },
            )
            assert create_resp.status_code == 201
            tenant_id = create_resp.json()["tenant"]["id"]

            # 3. Configure WhatsApp integration for the tenant
            wa_phone_id = f"phone_{uuid.uuid4().hex[:10]}"
            wa_resp = await admin_client.put(
                f"/api/v1/admin/tenants/{tenant_id}/whatsapp",
                json={
                    "phone_number_id": wa_phone_id,
                    "display_name": "Barbearia Central WA",
                    "is_active": True,
                },
            )
            assert wa_resp.status_code == 200
            assert wa_resp.json()["external_account_id"] == wa_phone_id

            # Verify tenant list includes WhatsApp summary & metrics endpoint responds cleanly
            list_resp = await admin_client.get("/api/v1/admin/tenants", params={"search": slug})
            assert list_resp.status_code == 200
            assert len(list_resp.json()) == 1
            assert list_resp.json()[0]["whatsapp"]["phone_number_id"] == wa_phone_id

            metrics_resp = await admin_client.get("/api/v1/admin/metrics")
            assert metrics_resp.status_code == 200
            assert metrics_resp.json()["active_tenants"] >= 1
            assert metrics_resp.json()["redis_status"] == "ok"

            # 4. Owner logs in via HttpOnly cookies and is blocked from /api/v1/admin/*
            owner_login = await owner_client.post(
                "/api/v1/auth/login",
                json={"email": owner_email, "password": "OwnerPassword123"},
            )
            assert owner_login.status_code == 200
            assert (await owner_client.get("/api/v1/admin/tenants")).status_code == 403

            # 5. Setup business hours, service, and professional (test max_professionals = 1 quota)
            bh_payload = [
                {"day_of_week": d, "start_time": "09:00:00", "end_time": "19:00:00"}
                for d in range(7)
            ]
            assert (
                await owner_client.put("/api/v1/app/business-hours", json=bh_payload)
            ).status_code == 200

            svc_resp = await owner_client.post(
                "/api/v1/app/services",
                json={"name": "Corte", "price_cents": 4500, "duration_minutes": 30},
            )
            assert svc_resp.status_code == 201
            svc_id = svc_resp.json()["id"]

            pro1 = await owner_client.post(
                "/api/v1/app/professionals",
                json={"name": "Marcos", "service_ids": [svc_id]},
            )
            assert pro1.status_code == 201
            pro_id = pro1.json()["id"]

            # 2nd professional must fail with 422 due to plan max_professionals=1
            pro2 = await owner_client.post(
                "/api/v1/app/professionals",
                json={"name": "Lucas", "service_ids": [svc_id]},
            )
            assert pro2.status_code == 422

            # 6. Create walk-in appointment with inline customer_name + customer_phone
            target_day = (datetime.now(tz=TZ) + timedelta(days=2)).replace(
                hour=14, minute=0, second=0, microsecond=0
            )
            appt_resp = await owner_client.post(
                "/api/v1/app/appointments",
                json={
                    "customer_name": "João Balcão",
                    "customer_phone": "+5511988881111",
                    "starts_at": target_day.isoformat(),
                    "items": [{"service_id": svc_id, "professional_id": pro_id}],
                },
            )
            assert appt_resp.status_code == 201
            appt_data = appt_resp.json()
            assert appt_data["customer_name"] == "João Balcão"
            assert appt_data["items"][0]["service_name"] == "Corte"
            assert appt_data["items"][0]["professional_name"] == "Marcos"
            appt_id = appt_data["id"]

            # 2nd appointment fails with 422 due to max_monthly_appointments=1
            appt2_resp = await owner_client.post(
                "/api/v1/app/appointments",
                json={
                    "customer_phone": "+5511988882222",
                    "starts_at": (target_day + timedelta(hours=1)).isoformat(),
                    "items": [{"service_id": svc_id, "professional_id": pro_id}],
                },
            )
            assert appt2_resp.status_code == 422

            # 7. Query daily agenda & update appointment status (confirm -> completed)
            day_list = await owner_client.get(
                "/api/v1/app/appointments",
                params={"date": target_day.date().isoformat(), "professional_id": pro_id},
            )
            assert day_list.status_code == 200
            assert len(day_list.json()) == 1

            status_resp = await owner_client.patch(
                f"/api/v1/app/appointments/{appt_id}/status",
                json={"status": "confirmed"},
            )
            assert status_resp.status_code == 200
            assert status_resp.json()["status"] == "confirmed"

            # 8. Quick block & list blocks for the day
            block_start = target_day.replace(hour=12, minute=0)
            block_end = target_day.replace(hour=13, minute=0)
            block_resp = await owner_client.post(
                "/api/v1/app/blocks",
                json={
                    "professional_id": pro_id,
                    "starts_at": block_start.isoformat(),
                    "ends_at": block_end.isoformat(),
                    "reason": "Almoço",
                },
            )
            assert block_resp.status_code == 201

            blocks_day = await owner_client.get(
                "/api/v1/app/blocks",
                params={"date": target_day.date().isoformat()},
            )
            assert blocks_day.status_code == 200
            assert len(blocks_day.json()) == 1
            assert blocks_day.json()[0]["reason"] == "Almoço"

            # 9. Handoff pause/list/resume flow
            pause_resp = await owner_client.post(
                "/api/v1/app/handoffs/+5511988881111/pause",
                json={"ttl_seconds": 1800},
            )
            assert pause_resp.status_code == 200
            assert pause_resp.json()["handoff_active"] is True

            resume_resp = await owner_client.post("/api/v1/app/handoffs/+5511988881111/resume")
            assert resume_resp.status_code == 200
            assert resume_resp.json()["handoff_active"] is False

            # 10. Super Admin suspends tenant -> Owner's next request is immediately blocked (403)
            suspend_resp = await admin_client.patch(
                f"/api/v1/admin/tenants/{tenant_id}",
                json={"is_active": False},
            )
            assert suspend_resp.status_code == 200
            assert suspend_resp.json()["is_active"] is False

            blocked_owner = await owner_client.get("/api/v1/app/tenant")
            assert blocked_owner.status_code == 403
