import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.modules.catalog.domain.models import Professional, ProfessionalService, Service
from app.modules.scheduling.domain.models import Appointment, Reminder
from app.modules.scheduling.domain.schemas import AppointmentCreateRequest, RequestedItemInput
from app.modules.scheduling.services import SchedulingService
from app.modules.scheduling.tasks import process_due_reminders
from app.modules.tenants.domain.models import Customer, Tenant, TenantBusinessHour, TenantChannel
from app.shared.db import Base, create_db_engine, create_session_factory
from app.shared.schemas import ChannelCredentials, ChannelKind, RespostaRica

INTEGRATION_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/hub_agendamento",
)
TZ = ZoneInfo("America/Sao_Paulo")


class _RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, RespostaRica, ChannelCredentials]] = []

    async def send_response(
        self,
        *,
        recipient_phone: str,
        response: RespostaRica,
        credentials: ChannelCredentials,
    ) -> str | None:
        self.sent.append((recipient_phone, response, credentials))
        return f"wamid.rem.{len(self.sent)}"

    async def download_media(
        self,
        *,
        media_id: str,
        credentials: ChannelCredentials,
    ) -> tuple[bytes, str]:
        return b"", "application/octet-stream"

    async def mark_as_read(
        self,
        *,
        message_id: str,
        credentials: ChannelCredentials,
    ) -> None:
        return None


class _RecordingRegistry:
    def __init__(self, sender: _RecordingSender) -> None:
        self._sender = sender

    def get(self, channel_type: ChannelKind) -> _RecordingSender:
        assert channel_type == "whatsapp"
        return self._sender


@pytest.fixture
async def pg_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine: AsyncEngine = create_db_engine(INTEGRATION_DB_URL, pool_size=5, max_overflow=5)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL unavailable: {exc}")

    yield create_session_factory(engine)
    await engine.dispose()


async def test_process_due_reminders_sends_templates_skips_future_and_cancels_stale(
    pg_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with pg_factory() as session:
        tenant = Tenant(
            name="Clínica Bem-Estar",
            slug=f"clinica-{uuid.uuid4().hex[:8]}",
            business_type="physiotherapy",
            timezone="America/Sao_Paulo",
            slot_step_minutes=30,
            reminder_offsets_minutes=[1440, 120],
        )
        session.add(tenant)
        await session.flush()

        for weekday in range(7):
            session.add(
                TenantBusinessHour(
                    tenant_id=tenant.id,
                    day_of_week=weekday,
                    start_time=time(8, 0),
                    end_time=time(20, 0),
                )
            )

        session.add(
            TenantChannel(
                tenant_id=tenant.id,
                channel_type="whatsapp",
                external_account_id=f"phone-{uuid.uuid4().hex[:8]}",
            )
        )
        svc = Service(
            tenant_id=tenant.id,
            name="Sessão Fisio",
            price_cents=12000,
            duration_minutes=60,
            buffer_minutes=0,
        )
        prof = Professional(tenant_id=tenant.id, name="Dra. Julia")
        customer = Customer(tenant_id=tenant.id, phone="5511966665555", name="Carlos")
        session.add_all([svc, prof, customer])
        await session.flush()
        session.add(
            ProfessionalService(
                tenant_id=tenant.id,
                professional_id=prof.id,
                service_id=svc.id,
            )
        )
        await session.commit()
        tenant_id, svc_id, prof_id, customer_id = tenant.id, svc.id, prof.id, customer.id

    base_now = datetime.now(tz=UTC)
    appt1_start = (base_now.astimezone(TZ) + timedelta(days=3)).replace(
        hour=14, minute=0, second=0, microsecond=0
    )
    appt2_start = appt1_start + timedelta(hours=2)

    async with pg_factory() as session:
        scheduling = SchedulingService(session)
        appt1 = await scheduling.create_appointment(
            tenant_id,
            AppointmentCreateRequest(
                customer_id=customer_id,
                starts_at=appt1_start,
                items=[RequestedItemInput(service_id=svc_id, professional_id=prof_id)],
            ),
            now=base_now,
        )
        appt2 = await scheduling.create_appointment(
            tenant_id,
            AppointmentCreateRequest(
                customer_id=customer_id,
                starts_at=appt2_start,
                items=[RequestedItemInput(service_id=svc_id, professional_id=prof_id)],
            ),
            now=base_now,
        )

        # Simulate appt2 being marked cancelled directly while a reminder is still pending
        appt2_row = await session.get(Appointment, appt2.id)
        assert appt2_row is not None
        appt2_row.status = "cancelled"
        await session.commit()

    # Advance clock to 23h before appt2 (both 24h reminders are DUE, both 2h reminders are FUTURE)
    dispatch_time = appt2_start.astimezone(UTC) - timedelta(hours=23)
    sender = _RecordingSender()
    registry = _RecordingRegistry(sender)
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        whatsapp_access_token=SecretStr("TOKEN_REMINDER"),
    )

    async with pg_factory() as session:
        counts = await process_due_reminders(
            session=session,
            settings=settings,
            channel_registry=registry,
            now=dispatch_time,
        )

    assert counts["sent"] >= 1
    assert counts["cancelled"] >= 1
    assert any(
        phone == "5511966665555"
        and resp.kind == "template"
        and resp.template is not None
        and f"CONFIRM_APPT:{appt1.id}" in resp.template.button_payloads
        and f"CANCEL_APPT:{appt1.id}" in resp.template.button_payloads
        for phone, resp, _ in sender.sent
    )

    # Verify appt1's 24h reminder is 'sent' and 2h reminder is still 'pending'
    async with pg_factory() as session:
        rem_appt1 = list(
            (
                await session.scalars(
                    select(Reminder)
                    .where(Reminder.appointment_id == appt1.id)
                    .order_by(Reminder.offset_minutes.desc())
                )
            ).all()
        )
        assert len(rem_appt1) == 2
        assert rem_appt1[0].offset_minutes == 1440 and rem_appt1[0].status == "sent"
        assert rem_appt1[0].external_message_id is not None
        assert rem_appt1[1].offset_minutes == 120 and rem_appt1[1].status == "pending"

        # Second run at the same dispatch_time must NOT re-send the already-sent reminder!
        sent_before = len(sender.sent)
        second_counts = await process_due_reminders(
            session=session,
            settings=settings,
            channel_registry=registry,
            now=dispatch_time,
        )
        assert second_counts["sent"] == 0
        assert len(sender.sent) == sent_before
