import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from pydantic_ai import Agent, BinaryContent, RunContext
from pydantic_ai.models import KnownModelName, Model
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.services import CatalogService
from app.modules.conversation.models import Message
from app.modules.conversation.tools import AgentDeps, AgentTurnOutput, register_agent_tools
from app.modules.tenants.adapters.sqlalchemy_repo import SqlAlchemyTenantRepository

_WEEKDAY_PT = (
    "Segunda",
    "Terça",
    "Quarta",
    "Quinta",
    "Sexta",
    "Sábado",
    "Domingo",
)


async def build_tenant_context_prompt(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    recent_messages: Sequence[Message] = (),
) -> str:
    """Build a structured Portuguese prompt context from tenant hours, catalog, FAQs and history."""
    tenant_repo = SqlAlchemyTenantRepository(session)
    tenant = await tenant_repo.get_by_id(tenant_id)
    if tenant is None:
        return "Estabelecimento não encontrado."

    tz = ZoneInfo(tenant.timezone)
    now_local = datetime.now(tz=UTC).astimezone(tz)
    business_hours = await tenant_repo.list_business_hours(tenant_id)
    catalog_svc = CatalogService(session)
    services = await catalog_svc.list_services(tenant_id, active_only=True)
    professionals = await catalog_svc.list_professionals(tenant_id, active_only=True)
    faqs = await catalog_svc.list_faqs(tenant_id, active_only=True)

    lines: list[str] = [
        f"Você é o assistente virtual do estabelecimento '{tenant.name}' ({tenant.business_type}).",
        f"Data/hora local atual: {now_local.strftime('%Y-%m-%d %H:%M')} ({tenant.timezone}).",
    ]
    if tenant.address:
        lines.append(f"Endereço: {tenant.address}")
    if tenant.phone:
        lines.append(f"Telefone: {tenant.phone}")
    lines.append(
        f"Política de cancelamento/remarcação: mínimo de {tenant.min_cancellation_hours}h "
        "de antecedência."
    )

    if business_hours:
        lines.append("\nHorários de funcionamento:")
        for bh in business_hours:
            day_label = _WEEKDAY_PT[bh.day_of_week]
            start_s = bh.start_time.strftime("%H:%M")
            end_s = bh.end_time.strftime("%H:%M")
            lines.append(f"- {day_label}: {start_s} às {end_s}")

    if services:
        lines.append("\nCatálogo de serviços:")
        for svc in services:
            price = f"R$ {svc.price_cents / 100:.2f}".replace(".", ",")
            desc = f" — {svc.description}" if svc.description else ""
            lines.append(f"- {svc.name} (id={svc.id}): {price}, {svc.duration_minutes} min{desc}")

    if professionals:
        lines.append("\nProfissionais:")
        for prof in professionals:
            lines.append(f"- {prof.name} (id={prof.id})")

    if faqs:
        lines.append("\nPerguntas Frequentes (FAQ):")
        for faq in faqs:
            lines.append(f"P: {faq.question}\nR: {faq.answer}")

    if recent_messages:
        lines.append("\nHistórico recente da conversa:")
        for msg in recent_messages:
            if not msg.content:
                continue
            speaker = "Cliente" if msg.sender_type == "customer" else "Assistente"
            lines.append(f"{speaker}: {msg.content}")

    lines.append(
        "\nRegras obrigatórias:\n"
        "1. Responda sempre em português brasileiro, de forma educada, objetiva e sem inventar "
        "preços, horários ou políticas que não estejam no contexto acima.\n"
        "2. Você NUNCA confirma nem grava agendamentos sozinho. Quando o cliente quiser agendar, "
        "retorne intent='start_booking' (preenchendo suggested_service_ids e suggested_date se "
        "mencionados) para que o fluxo interativo determinístico conclua a reserva.\n"
        "3. Quando o cliente pedir atendente humano, reclamar ou sair do escopo, retorne "
        "intent='request_human'."
    )
    return "\n".join(lines)


def create_conversation_agent(
    model: Model | KnownModelName | str | None = None,
) -> Agent[AgentDeps, AgentTurnOutput]:
    """Create the Pydantic AI agent with dynamic tenant instructions and typed tools."""
    agent: Agent[AgentDeps, AgentTurnOutput] = Agent(
        model=model,
        deps_type=AgentDeps,
        output_type=AgentTurnOutput,
        defer_model_check=True,
    )

    @agent.instructions
    def dynamic_instructions(ctx: RunContext[AgentDeps]) -> str:
        prompt = ctx.deps.tenant_context_prompt
        if ctx.deps.active_flow_note:
            prompt += (
                "\n\nNota de contexto atual: o cliente está no meio de um fluxo de agendamento "
                f"({ctx.deps.active_flow_note}) e enviou uma mensagem livre. Responda a dúvida "
                "normalmente e diga que ele pode continuar escolhendo nas opções abaixo."
            )
        return prompt

    register_agent_tools(agent)
    return agent


conversation_agent = create_conversation_agent()


async def run_agent_turn(
    *,
    deps: AgentDeps,
    model: Model | KnownModelName | str,
    text: str | None = None,
    audio: tuple[bytes, str] | None = None,
    agent: Agent[AgentDeps, AgentTurnOutput] | None = None,
) -> AgentTurnOutput:
    """Execute one conversational turn using text and/or native multimodal audio bytes."""
    active_agent = agent or conversation_agent

    if audio is not None:
        audio_bytes, raw_mime = audio
        # Normalize MIME type (e.g. "audio/ogg; codecs=opus" -> "audio/ogg")
        clean_mime = raw_mime.split(";")[0].strip() or "audio/ogg"
        prompt_parts: list[str | BinaryContent] = [
            text or "Ouça o áudio enviado pelo cliente e responda adequadamente.",
            BinaryContent(data=audio_bytes, media_type=clean_mime),
        ]
        result = await active_agent.run(prompt_parts, deps=deps, model=model)
        return result.output

    user_prompt = text or "Olá"
    result = await active_agent.run(user_prompt, deps=deps, model=model)
    return result.output
