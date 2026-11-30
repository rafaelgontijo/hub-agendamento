import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.services import CatalogService
from app.modules.scheduling.domain.schemas import AvailabilityQueryRequest, RequestedItemInput
from app.modules.scheduling.services import SchedulingService

AgentIntent = Literal[
    "answer_faq",
    "start_booking",
    "list_appointments",
    "cancel_appointment",
    "reschedule_appointment",
    "request_human",
]


class AgentTurnOutput(BaseModel):
    """Structured output returned by the Pydantic AI conversational agent."""

    reply_text: str = Field(
        description="Resposta curta, simpática e natural em português brasileiro para o cliente."
    )
    intent: AgentIntent = Field(
        default="answer_faq",
        description=(
            "Intenção principal detectada: 'answer_faq' para responder dúvidas, "
            "'start_booking' quando o cliente quer agendar, 'list_appointments' para ver "
            "agendamentos, 'cancel_appointment' para cancelar, 'reschedule_appointment' para "
            "remarcar, ou 'request_human' quando pedir atendente humano ou demonstrar frustração."
        ),
    )
    suggested_service_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description="UUIDs dos serviços do catálogo mencionados pelo cliente, se houver.",
    )
    suggested_date: str | None = Field(
        default=None,
        description="Data mencionada pelo cliente no formato YYYY-MM-DD, se houver.",
    )
    handoff_reason: str | None = Field(
        default=None,
        description="Motivo curto quando intent == 'request_human'.",
    )


@dataclass(slots=True)
class AgentDeps:
    """Typed dependencies injected into every Pydantic AI tool call."""

    session: AsyncSession
    tenant_id: uuid.UUID
    customer_id: uuid.UUID
    customer_phone: str
    tenant_context_prompt: str
    active_flow_note: str | None = None


def register_agent_tools(agent: Agent[AgentDeps, AgentTurnOutput]) -> None:
    """Attach read-only typed tools querying catalog/ and scheduling/ to the agent."""

    @agent.tool
    async def list_catalog_services(ctx: RunContext[AgentDeps]) -> list[dict[str, Any]]:
        """Lista todos os serviços ativos do estabelecimento com preço, duração e ID."""
        services = await CatalogService(ctx.deps.session).list_services(
            ctx.deps.tenant_id,
            active_only=True,
        )
        return [
            {
                "id": str(s.id),
                "name": s.name,
                "description": s.description,
                "price_brl": f"R$ {s.price_cents / 100:.2f}".replace(".", ","),
                "duration_minutes": s.duration_minutes,
            }
            for s in services
        ]

    @agent.tool
    async def list_professionals(ctx: RunContext[AgentDeps]) -> list[dict[str, Any]]:
        """Lista profissionais ativos do estabelecimento e os IDs de serviços que executam."""
        professionals = await CatalogService(ctx.deps.session).list_professionals(
            ctx.deps.tenant_id,
            active_only=True,
        )
        return [
            {
                "id": str(p.id),
                "name": p.name,
                "bio": p.bio,
                "service_ids": [str(sid) for sid in p.service_ids],
            }
            for p in professionals
        ]

    @agent.tool
    async def check_availability(
        ctx: RunContext[AgentDeps],
        target_date: str,
        service_ids: list[str],
        professional_id: str | None = None,
    ) -> dict[str, Any]:
        """Consulta horários disponíveis em uma data (YYYY-MM-DD) para os serviços informados."""
        try:
            parsed_date = date.fromisoformat(target_date)
            prof_uuid = uuid.UUID(professional_id) if professional_id else None
            items = [
                RequestedItemInput(service_id=uuid.UUID(sid), professional_id=prof_uuid)
                for sid in service_ids
            ]
        except ValueError as exc:
            return {"error": f"Parâmetros inválidos: {exc}", "slots": []}

        slots = await SchedulingService(ctx.deps.session).get_availability(
            ctx.deps.tenant_id,
            AvailabilityQueryRequest(target_date=parsed_date, items=items),
        )
        return {
            "date": target_date,
            "available_count": len(slots),
            "slots": [slot.starts_at.strftime("%H:%M") for slot in slots[:12]],
        }

    @agent.tool
    async def list_my_appointments(ctx: RunContext[AgentDeps]) -> list[dict[str, Any]]:
        """Lista os agendamentos ativos (scheduled/confirmed) do cliente atual."""
        appointments = await SchedulingService(ctx.deps.session).list_appointments(
            ctx.deps.tenant_id,
            customer_id=ctx.deps.customer_id,
        )
        active = [a for a in appointments if a.status in {"scheduled", "confirmed"}]
        return [
            {
                "id": str(a.id),
                "status": a.status,
                "starts_at": a.starts_at.isoformat(),
                "ends_at": a.ends_at.isoformat(),
                "total_price_brl": f"R$ {a.total_price_cents / 100:.2f}".replace(".", ","),
            }
            for a in active
        ]
