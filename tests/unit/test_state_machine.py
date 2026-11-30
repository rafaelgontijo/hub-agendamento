import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.modules.catalog.domain.models import Professional, ProfessionalService, Service
from app.modules.conversation.debounce import DebouncedBatch
from app.modules.conversation.models import Message
from app.modules.conversation.state_machine import (
    ConversationOrchestrator,
    handoff_redis_key,
)
from app.modules.conversation.tools import AgentDeps, AgentTurnOutput
from app.modules.scheduling.domain.models import Appointment
from app.modules.tenants.domain.models import Tenant, TenantBusinessHour
from app.shared.db import Base, create_db_engine, create_session_factory
from app.shared.schemas import MensagemCanonica

INTEGRATION_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/hub_agendamento",
)
TZ = ZoneInfo("America/Sao_Paulo")


class _InMemoryKVRedis:
    """Minimal async Redis stub for get/set/delete in state-machine tests."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, *, ex: int | None = None) -> bool:
        self.store[key] = value
        return True

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0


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


def _batch(
    *,
    tenant_id: uuid.UUID,
    phone: str,
    kind: str = "text",
    text_body: str | None = None,
    action_id: str | None = None,
    action_title: str | None = None,
) -> DebouncedBatch:
    msg = MensagemCanonica(
        message_id=f"wamid.{uuid.uuid4().hex[:10]}",
        tenant_id=tenant_id,
        channel="whatsapp",
        channel_account_id="100200300",
        customer_phone=phone,
        customer_name="João Cliente",
        kind=kind,  # type: ignore[arg-type]
        text=text_body,
        action_id=action_id,
        action_title=action_title,
        timestamp=datetime.now(tz=UTC),
    )
    return DebouncedBatch(messages=(msg,), combined_text=text_body)


async def _seed_salon(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    async with factory() as session:
        tenant = Tenant(
            name="Studio Flow",
            slug=f"studio-{uuid.uuid4().hex[:8]}",
            business_type="salon",
            timezone="America/Sao_Paulo",
            slot_step_minutes=30,
            min_cancellation_hours=2,
        )
        session.add(tenant)
        await session.flush()

        for weekday in range(7):
            session.add(
                TenantBusinessHour(
                    tenant_id=tenant.id,
                    day_of_week=weekday,
                    start_time=time(9, 0),
                    end_time=time(18, 0),
                )
            )

        svc_hair = Service(
            tenant_id=tenant.id,
            name="Corte",
            price_cents=6000,
            duration_minutes=30,
            buffer_minutes=5,
        )
        svc_nails = Service(
            tenant_id=tenant.id,
            name="Manicure",
            price_cents=4000,
            duration_minutes=30,
            buffer_minutes=5,
        )
        prof_a = Professional(tenant_id=tenant.id, name="Ana")
        prof_b = Professional(tenant_id=tenant.id, name="Bia")
        session.add_all([svc_hair, svc_nails, prof_a, prof_b])
        await session.flush()

        session.add_all(
            [
                ProfessionalService(
                    tenant_id=tenant.id,
                    professional_id=prof_a.id,
                    service_id=svc_hair.id,
                ),
                ProfessionalService(
                    tenant_id=tenant.id,
                    professional_id=prof_b.id,
                    service_id=svc_nails.id,
                ),
            ]
        )
        await session.commit()
        return tenant.id, svc_hair.id, svc_nails.id, prof_a.id, prof_b.id


async def test_full_multi_service_booking_with_faq_deviation_preserving_state(
    pg_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id, svc_hair, svc_nails, prof_a, _prof_b = await _seed_salon(pg_factory)
    phone = f"55119{uuid.uuid4().int % 100000000:08d}"
    redis = _InMemoryKVRedis()
    settings = Settings(_env_file=None, app_env="testing")  # type: ignore[call-arg]
    fixed_now = (datetime.now(tz=TZ) + timedelta(days=2)).replace(
        hour=8, minute=0, second=0, microsecond=0
    )

    async def scripted_agent(
        deps: AgentDeps,
        text_body: str | None,
        _audio: tuple[bytes, str] | None,
    ) -> AgentTurnOutput:
        if text_body and "Pix" in text_body:
            assert deps.active_flow_note is not None
            return AgentTurnOutput(reply_text="Sim, aceitamos Pix!", intent="answer_faq")
        return AgentTurnOutput(reply_text="Vamos agendar!", intent="start_booking")

    async def send(batch: DebouncedBatch):
        async with pg_factory() as session:
            orch = ConversationOrchestrator(
                session=session,
                redis=redis,  # type: ignore[arg-type]
                settings=settings,
                agent_runner=scripted_agent,
            )
            return await orch.handle_batch(batch, now=fixed_now)

    # 1. Free-text triggers booking flow -> interactive service list
    r1 = await send(_batch(tenant_id=tenant_id, phone=phone, text_body="Quero agendar"))
    assert r1.responses[0].kind == "interactive_list"

    # 2. Pick service 1 (Hair) -> ask to add more or continue
    r2 = await send(
        _batch(
            tenant_id=tenant_id,
            phone=phone,
            kind="interactive_list",
            action_id=f"svc:{svc_hair}",
        )
    )
    assert r2.responses[0].kind == "reply_buttons"

    # 3. Click "Adicionar serviço" -> pick service 2 (Nails) -> click "Continuar"
    await send(
        _batch(
            tenant_id=tenant_id,
            phone=phone,
            kind="interactive_button",
            action_id="svc_more:add",
        )
    )
    await send(
        _batch(
            tenant_id=tenant_id,
            phone=phone,
            kind="interactive_list",
            action_id=f"svc:{svc_nails}",
        )
    )
    r_prof1 = await send(
        _batch(
            tenant_id=tenant_id,
            phone=phone,
            kind="interactive_button",
            action_id="svc_more:done",
        )
    )
    assert r_prof1.responses[0].kind == "interactive_list"

    # 4. Pick Prof A for Hair, "Sem preferência" (prof:any -> resolves to Prof B) for Nails
    r_prof2 = await send(
        _batch(
            tenant_id=tenant_id,
            phone=phone,
            kind="interactive_list",
            action_id=f"prof:{prof_a}",
        )
    )
    assert r_prof2.responses[0].kind == "interactive_list"
    r_dates = await send(
        _batch(tenant_id=tenant_id, phone=phone, kind="interactive_list", action_id="prof:any")
    )
    assert r_dates.responses[0].kind == "interactive_list"
    chosen_date_id = r_dates.responses[0].list_sections[0].rows[0].id

    # 5. Pick date -> get available slots -> pick first slot
    r_slots = await send(
        _batch(
            tenant_id=tenant_id,
            phone=phone,
            kind="interactive_list",
            action_id=chosen_date_id,
        )
    )
    assert r_slots.responses[0].kind == "interactive_list"
    chosen_slot_id = r_slots.responses[0].list_sections[0].rows[0].id

    r_confirm = await send(
        _batch(
            tenant_id=tenant_id,
            phone=phone,
            kind="interactive_list",
            action_id=chosen_slot_id,
        )
    )
    assert r_confirm.responses[0].kind == "reply_buttons"
    assert "R$ 100,00" in (r_confirm.responses[0].text or "")

    # 6. Mid-flow free-text deviation ("Vocês aceitam Pix?") -> answers FAQ WITHOUT losing state!
    r_faq = await send(
        _batch(tenant_id=tenant_id, phone=phone, text_body="Antes de confirmar, aceitam Pix?")
    )
    assert r_faq.responses[0].text == "Sim, aceitamos Pix!"

    # 7. Confirm booking -> atomically persisted with 2 items (Prof A + Prof B)!
    r_done = await send(
        _batch(tenant_id=tenant_id, phone=phone, kind="interactive_button", action_id="confirm:yes")
    )
    assert "confirmado" in (r_done.responses[0].text or "").lower()

    async with pg_factory() as session:
        appts = list(
            (
                await session.scalars(select(Appointment).where(Appointment.tenant_id == tenant_id))
            ).all()
        )
        assert len(appts) == 1
        assert appts[0].total_price_cents == 10000

    # 8. Template Quick Reply CONFIRM_APPT transitions status to confirmed
    r_tpl = await send(
        _batch(
            tenant_id=tenant_id,
            phone=phone,
            kind="template_quick_reply",
            action_id=f"CONFIRM_APPT:{appts[0].id}",
        )
    )
    assert "confirmada" in (r_tpl.responses[0].text or "").lower()


async def test_human_handoff_silences_bot_and_persists_messages(
    pg_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id, *_ = await _seed_salon(pg_factory)
    phone = f"55119{uuid.uuid4().int % 100000000:08d}"
    redis = _InMemoryKVRedis()
    settings = Settings(_env_file=None, app_env="testing")  # type: ignore[call-arg]

    async def human_intent_agent(
        _deps: AgentDeps,
        _text: str | None,
        _audio: tuple[bytes, str] | None,
    ) -> AgentTurnOutput:
        return AgentTurnOutput(
            reply_text="Vou chamar um atendente humano para você!",
            intent="request_human",
            handoff_reason="Cliente pediu atendimento humano",
        )

    # 1. Customer requests human -> bot replies once & activates Redis handoff key
    async with pg_factory() as session:
        orch = ConversationOrchestrator(
            session=session,
            redis=redis,  # type: ignore[arg-type]
            settings=settings,
            agent_runner=human_intent_agent,
        )
        r1 = await orch.handle_batch(
            _batch(tenant_id=tenant_id, phone=phone, text_body="Quero falar com o gerente")
        )
        assert r1.handoff_active is True
        assert len(r1.responses) == 1
        assert handoff_redis_key(tenant_id, phone) in redis.store

    # 2. Next message during handoff -> bot stays completely silent, message persisted in DB!
    async with pg_factory() as session:
        orch = ConversationOrchestrator(
            session=session,
            redis=redis,  # type: ignore[arg-type]
            settings=settings,
            agent_runner=human_intent_agent,
        )
        r2 = await orch.handle_batch(
            _batch(tenant_id=tenant_id, phone=phone, text_body="Alô, tem alguém aí?")
        )
        assert r2.handoff_active is True
        assert r2.responses == []

        msgs = list(
            (
                await session.scalars(
                    select(Message).where(Message.conversation_id == r2.conversation_id)
                )
            ).all()
        )
        assert any(m.content == "Alô, tem alguém aí?" and m.direction == "inbound" for m in msgs)

    # 3. Unsupported media returns polite fallback after handoff is deactivated
    async with pg_factory() as session:
        orch = ConversationOrchestrator(
            session=session,
            redis=redis,  # type: ignore[arg-type]
            settings=settings,
            agent_runner=human_intent_agent,
        )
        await orch.deactivate_handoff(tenant_id, phone)
        r3 = await orch.handle_batch(
            _batch(tenant_id=tenant_id, phone=phone, kind="unsupported_media")
        )
        assert r3.handoff_active is False
        assert "texto, áudio" in (r3.responses[0].text or "")
