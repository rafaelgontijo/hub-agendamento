import os
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic_ai import BinaryContent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.catalog.domain.models import (
    FaqEntry,
    Professional,
    ProfessionalService,
    Service,
)
from app.modules.conversation.agent import (
    build_tenant_context_prompt,
    create_conversation_agent,
    run_agent_turn,
)
from app.modules.conversation.tools import AgentDeps
from app.modules.tenants.domain.models import Customer, Tenant, TenantBusinessHour
from app.shared.db import Base, create_db_engine, create_session_factory

INTEGRATION_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/hub_agendamento",
)
TZ = ZoneInfo("America/Sao_Paulo")


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine: AsyncEngine = create_db_engine(INTEGRATION_DB_URL, pool_size=5, max_overflow=5)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL unavailable: {exc}")

    factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
    async with factory() as session:
        try:
            yield session
        finally:
            await session.rollback()
    await engine.dispose()


async def _seed_catalog_for_agent(
    session: AsyncSession,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    tenant = Tenant(
        name="Barbearia Viking",
        slug=f"viking-{uuid.uuid4().hex[:8]}",
        business_type="barbershop",
        address="Rua das Flores, 123",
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
                end_time=time(19, 0),
            )
        )

    service = Service(
        tenant_id=tenant.id,
        name="Corte Degradê",
        price_cents=5500,
        duration_minutes=40,
        buffer_minutes=5,
    )
    prof = Professional(tenant_id=tenant.id, name="Lucas")
    faq = FaqEntry(
        tenant_id=tenant.id,
        question="Vocês aceitam Pix?",
        answer="Sim! Aceitamos Pix, débito e crédito.",
        category="pagamentos",
    )
    customer = Customer(tenant_id=tenant.id, phone="+5511977770001", name="Rafael")
    session.add_all([service, prof, faq, customer])
    await session.flush()
    session.add(
        ProfessionalService(
            tenant_id=tenant.id,
            professional_id=prof.id,
            service_id=service.id,
        )
    )
    await session.flush()
    return tenant.id, customer.id, service.id, prof.id


async def test_build_tenant_context_prompt_includes_catalog_hours_and_faq(
    db_session: AsyncSession,
) -> None:
    tenant_id, _customer_id, _svc_id, _prof_id = await _seed_catalog_for_agent(db_session)
    prompt = await build_tenant_context_prompt(db_session, tenant_id)

    assert "Barbearia Viking" in prompt
    assert "Rua das Flores, 123" in prompt
    assert "Corte Degradê" in prompt
    assert "R$ 55,00" in prompt
    assert "Lucas" in prompt
    assert "Vocês aceitam Pix?" in prompt
    assert "Aceitamos Pix, débito e crédito." in prompt


async def test_agent_executes_typed_tools_via_test_model(db_session: AsyncSession) -> None:
    tenant_id, customer_id, _svc_id, _prof_id = await _seed_catalog_for_agent(db_session)
    prompt = await build_tenant_context_prompt(db_session, tenant_id)
    deps = AgentDeps(
        session=db_session,
        tenant_id=tenant_id,
        customer_id=customer_id,
        customer_phone="+5511977770001",
        tenant_context_prompt=prompt,
    )

    agent = create_conversation_agent()
    test_model = TestModel(
        call_tools=["list_catalog_services", "list_professionals", "list_my_appointments"],
        custom_output_args={
            "reply_text": "Temos Corte Degradê por R$ 55,00 com o Lucas!",
            "intent": "answer_faq",
        },
    )

    output = await run_agent_turn(
        deps=deps,
        model=test_model,
        text="Quais serviços vocês têm?",
        agent=agent,
    )
    assert output.intent == "answer_faq"
    assert "Corte Degradê" in output.reply_text


async def test_agent_forwards_native_audio_binary_content_and_availability_tool(
    db_session: AsyncSession,
) -> None:
    tenant_id, customer_id, svc_id, _prof_id = await _seed_catalog_for_agent(db_session)
    prompt = await build_tenant_context_prompt(db_session, tenant_id)
    deps = AgentDeps(
        session=db_session,
        tenant_id=tenant_id,
        customer_id=customer_id,
        customer_phone="+5511977770001",
        tenant_context_prompt=prompt,
    )

    saw_audio_binary = False
    target_date = (datetime.now(tz=TZ) + timedelta(days=2)).date().isoformat()
    step = {"count": 0}

    def fake_llm(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal saw_audio_binary
        for msg in messages:
            for part in getattr(msg, "parts", []):
                content = getattr(part, "content", None)
                if isinstance(content, list):
                    for item in content:
                        if isinstance(item, BinaryContent) and item.media_type == "audio/ogg":
                            saw_audio_binary = True

        # First call invokes check_availability tool; second returns structured output
        if step["count"] == 0:
            step["count"] += 1
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="check_availability",
                        args={"target_date": target_date, "service_ids": [str(svc_id)]},
                    )
                ]
            )

        output_tool = info.output_tools[0].name if info.output_tools else None
        if output_tool:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name=output_tool,
                        args={
                            "reply_text": "Ouvi seu áudio! Temos vários horários livres.",
                            "intent": "start_booking",
                            "suggested_service_ids": [str(svc_id)],
                            "suggested_date": target_date,
                        },
                    )
                ]
            )
        return ModelResponse(parts=[TextPart(content="ok")])

    agent = create_conversation_agent()
    output = await run_agent_turn(
        deps=deps,
        model=FunctionModel(fake_llm),
        audio=(b"FAKE_OPUS_BYTES", "audio/ogg; codecs=opus"),
        agent=agent,
    )

    assert saw_audio_binary is True
    assert output.intent == "start_booking"
    assert output.suggested_service_ids == [svc_id]
    assert output.suggested_date == target_date
