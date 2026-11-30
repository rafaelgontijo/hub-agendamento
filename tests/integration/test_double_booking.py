import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx2
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.main import create_app
from app.modules.auth.domain.models import User
from app.modules.catalog.domain.models import Professional, ProfessionalService, Service
from app.modules.scheduling.domain.models import Appointment, AppointmentItem, Reminder
from app.modules.scheduling.domain.schemas import (
    AppointmentCancelRequest,
    AppointmentCreateRequest,
    AppointmentRescheduleRequest,
    RequestedItemInput,
)
from app.modules.scheduling.services import SchedulingService
from app.modules.tenants.domain.models import Customer, Tenant, TenantBusinessHour
from app.shared.db import Base, create_db_engine, create_session_factory
from app.shared.models import BusinessRuleError, SlotConflictError
from app.shared.security import hash_password

INTEGRATION_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/hub_agendamento",
)
TZ = ZoneInfo("America/Sao_Paulo")


@pytest.fixture
async def pg_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_db_engine(INTEGRATION_DB_URL, pool_size=15, max_overflow=10)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL integration database unavailable: {exc}")

    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def pg_session_factory(
    pg_engine: AsyncEngine,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    factory = create_session_factory(pg_engine)
    yield factory


async def _seed_tenant_fixture(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    """Create an isolated tenant with business hours, 1 service, 1 professional, and 1 customer."""
    slug = f"barbearia-{uuid.uuid4().hex[:8]}"
    async with factory() as session:
        tenant = Tenant(
            name="Barbearia Teste",
            slug=slug,
            business_type="barbershop",
            timezone="America/Sao_Paulo",
            slot_step_minutes=30,
            min_cancellation_hours=2,
            reminder_offsets_minutes=[1440, 120],
        )
        session.add(tenant)
        await session.flush()

        for weekday in range(7):
            session.add(
                TenantBusinessHour(
                    tenant_id=tenant.id,
                    day_of_week=weekday,
                    start_time=time(9, 0),
                    end_time=time(19, 0),
                )
            )

        service = Service(
            tenant_id=tenant.id,
            name="Corte Social",
            price_cents=5000,
            duration_minutes=30,
            buffer_minutes=10,
        )
        professional = Professional(tenant_id=tenant.id, name="Carlos")
        customer = Customer(tenant_id=tenant.id, phone="+5511999990001", name="Cliente 1")
        session.add_all([service, professional, customer])
        await session.flush()

        session.add(
            ProfessionalService(
                tenant_id=tenant.id,
                professional_id=professional.id,
                service_id=service.id,
            )
        )
        await session.commit()
        return tenant.id, service.id, professional.id, customer.id, tenant.id


async def test_concurrent_double_booking_allows_exactly_one_winner(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id, service_id, prof_id, customer_id, _ = await _seed_tenant_fixture(pg_session_factory)
    target_start = (datetime.now(tz=TZ) + timedelta(days=3)).replace(
        hour=14, minute=0, second=0, microsecond=0
    )

    async def attempt_booking() -> str:
        async with pg_session_factory() as session:
            svc = SchedulingService(session)
            try:
                await svc.create_appointment(
                    tenant_id,
                    AppointmentCreateRequest(
                        customer_id=customer_id,
                        starts_at=target_start,
                        items=[RequestedItemInput(service_id=service_id, professional_id=prof_id)],
                    ),
                )
                return "booked"
            except SlotConflictError:
                return "conflict"

    results = await asyncio.gather(*(attempt_booking() for _ in range(6)))
    assert results.count("booked") == 1
    assert results.count("conflict") == 5

    async with pg_session_factory() as session:
        count = await session.scalar(
            select(func.count(AppointmentItem.id)).where(
                AppointmentItem.tenant_id == tenant_id,
                AppointmentItem.professional_id == prof_id,
                AppointmentItem.status != "cancelled",
            )
        )
        assert count == 1


async def test_gist_exclusion_constraint_blocks_direct_overlap_and_allows_after_cancel(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id, service_id, prof_id, customer_id, _ = await _seed_tenant_fixture(pg_session_factory)
    target_start = (datetime.now(tz=TZ) + timedelta(days=4)).replace(
        hour=10, minute=0, second=0, microsecond=0
    )

    async with pg_session_factory() as session:
        created = await SchedulingService(session).create_appointment(
            tenant_id,
            AppointmentCreateRequest(
                customer_id=customer_id,
                starts_at=target_start,
                items=[RequestedItemInput(service_id=service_id, professional_id=prof_id)],
            ),
        )

    # Attempt raw DB insert overlapping the buffer window [10:30, 10:40) -> MUST fail at DB level
    async with pg_session_factory() as session:
        rogue_appt = Appointment(
            tenant_id=tenant_id,
            customer_id=customer_id,
            status="scheduled",
            starts_at=target_start + timedelta(minutes=35),
            ends_at=target_start + timedelta(minutes=65),
            total_price_cents=5000,
        )
        session.add(rogue_appt)
        await session.flush()
        session.add(
            AppointmentItem(
                tenant_id=tenant_id,
                appointment_id=rogue_appt.id,
                service_id=service_id,
                professional_id=prof_id,
                sequence_order=0,
                price_cents=5000,
                duration_minutes=30,
                buffer_minutes=0,
                time_slot=Range(
                    target_start + timedelta(minutes=35),
                    target_start + timedelta(minutes=65),
                    bounds="[)",
                ),
                status="scheduled",
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()

    # Cancel original appointment -> slot becomes free again!
    async with pg_session_factory() as session:
        cancelled = await SchedulingService(session).cancel_appointment(
            tenant_id,
            created.id,
            AppointmentCancelRequest(reason="Cliente pediu", enforce_policy=True),
        )
        assert cancelled.status == "cancelled"
        assert all(item.status == "cancelled" for item in cancelled.items)

    # Re-book exact same slot -> succeeds!
    async with pg_session_factory() as session:
        rebooked = await SchedulingService(session).create_appointment(
            tenant_id,
            AppointmentCreateRequest(
                customer_id=customer_id,
                starts_at=target_start,
                items=[RequestedItemInput(service_id=service_id, professional_id=prof_id)],
            ),
        )
        assert rebooked.status == "scheduled"
        assert rebooked.id != created.id


async def test_atomic_reschedule_and_cancellation_policy(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id, service_id, prof_id, customer_id, _ = await _seed_tenant_fixture(pg_session_factory)
    first_start = (datetime.now(tz=TZ) + timedelta(days=5)).replace(
        hour=15, minute=0, second=0, microsecond=0
    )
    second_start = first_start + timedelta(hours=2)

    async with pg_session_factory() as session:
        appt = await SchedulingService(session).create_appointment(
            tenant_id,
            AppointmentCreateRequest(
                customer_id=customer_id,
                starts_at=first_start,
                items=[RequestedItemInput(service_id=service_id, professional_id=prof_id)],
            ),
        )

    # Policy check: trying to cancel only 1 hour before start fails (min_cancellation_hours = 2)
    async with pg_session_factory() as session:
        with pytest.raises(BusinessRuleError):
            await SchedulingService(session).cancel_appointment(
                tenant_id,
                appt.id,
                AppointmentCancelRequest(enforce_policy=True),
                now=first_start - timedelta(hours=1),
            )

    # Atomic reschedule
    async with pg_session_factory() as session:
        rescheduled = await SchedulingService(session).reschedule_appointment(
            tenant_id,
            appt.id,
            AppointmentRescheduleRequest(new_starts_at=second_start),
        )
        assert rescheduled.rescheduled_from_id == appt.id
        assert rescheduled.starts_at == second_start

    async with pg_session_factory() as session:
        old_reminders = list(
            (
                await session.scalars(select(Reminder).where(Reminder.appointment_id == appt.id))
            ).all()
        )
        new_reminders = list(
            (
                await session.scalars(
                    select(Reminder).where(Reminder.appointment_id == rescheduled.id)
                )
            ).all()
        )
        assert len(old_reminders) == 2
        assert all(r.status == "cancelled" for r in old_reminders)
        assert len(new_reminders) == 2
        assert all(r.status == "pending" for r in new_reminders)


async def test_api_auth_rbac_and_multi_tenant_isolation(
    pg_engine: AsyncEngine,
) -> None:
    factory = create_session_factory(pg_engine)
    owner_a_email = f"owner-a-{uuid.uuid4().hex[:6]}@example.com"
    owner_b_email = f"owner-b-{uuid.uuid4().hex[:6]}@example.com"

    async with factory() as session:
        tenant_a = Tenant(name="Salão A", slug=f"salao-a-{uuid.uuid4().hex[:6]}")
        tenant_b = Tenant(name="Salão B", slug=f"salao-b-{uuid.uuid4().hex[:6]}")
        session.add_all([tenant_a, tenant_b])
        await session.flush()
        session.add_all(
            [
                User(
                    tenant_id=tenant_a.id,
                    email=owner_a_email,
                    full_name="Owner A",
                    password_hash=hash_password("password123"),
                    role="owner",
                ),
                User(
                    tenant_id=tenant_b.id,
                    email=owner_b_email,
                    full_name="Owner B",
                    password_hash=hash_password("password123"),
                    role="owner",
                ),
            ]
        )
        await session.commit()

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        database_url=INTEGRATION_DB_URL,
        redis_url="redis://localhost:6379/15",
    )
    fastapi_app = create_app(settings=settings)
    async with fastapi_app.router.lifespan_context(fastapi_app):
        transport = httpx2.ASGITransport(app=fastapi_app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as client:
            login_a = await client.post(
                "/api/v1/auth/login",
                json={"email": owner_a_email, "password": "password123"},
            )
            assert login_a.status_code == 200
            headers_a = {"Authorization": f"Bearer {login_a.json()['access_token']}"}
            client.cookies.clear()

            # Create a staff user in Tenant A and verify RBAC blocks owner-only service creation
            staff_email = f"staff-a-{uuid.uuid4().hex[:6]}@example.com"
            create_staff = await client.post(
                "/api/v1/tenants/users",
                headers=headers_a,
                json={
                    "email": staff_email,
                    "full_name": "Staff A",
                    "password": "password123",
                    "role": "staff",
                },
            )
            assert create_staff.status_code == 201

            login_staff = await client.post(
                "/api/v1/auth/login",
                json={"email": staff_email, "password": "password123"},
            )
            assert login_staff.status_code == 200
            staff_headers = {"Authorization": f"Bearer {login_staff.json()['access_token']}"}
            client.cookies.clear()

            forbidden_resp = await client.post(
                "/api/v1/catalog/services",
                headers=staff_headers,
                json={"name": "Corte", "price_cents": 4000, "duration_minutes": 30},
            )
            assert forbidden_resp.status_code == 403

            # Owner A creates a service
            svc_resp = await client.post(
                "/api/v1/catalog/services",
                headers=headers_a,
                json={"name": "Corte Feminino", "price_cents": 8000, "duration_minutes": 45},
            )
            assert svc_resp.status_code == 201
            service_a_id = svc_resp.json()["id"]

            # Owner B logs in and verifies Tenant B sees zero services from Tenant A
            login_b = await client.post(
                "/api/v1/auth/login",
                json={"email": owner_b_email, "password": "password123"},
            )
            assert login_b.status_code == 200
            headers_b = {"Authorization": f"Bearer {login_b.json()['access_token']}"}
            client.cookies.clear()

            list_b = await client.get("/api/v1/catalog/services", headers=headers_b)
            assert list_b.status_code == 200
            assert list_b.json() == []

            # Tenant B cannot update Tenant A's service
            patch_cross = await client.patch(
                f"/api/v1/catalog/services/{service_a_id}",
                headers=headers_b,
                json={"price_cents": 100},
            )
            assert patch_cross.status_code == 404

            assert datetime.now(tz=UTC).tzinfo is not None
