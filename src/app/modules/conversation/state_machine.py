import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import orjson
from pydantic import BaseModel, Field
from pydantic_ai.models import KnownModelName, Model
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.catalog.services import CatalogService
from app.modules.conversation.agent import build_tenant_context_prompt, run_agent_turn
from app.modules.conversation.debounce import DebouncedBatch
from app.modules.conversation.models import Conversation
from app.modules.conversation.repository import SqlAlchemyConversationRepository
from app.modules.conversation.tools import AgentDeps, AgentTurnOutput
from app.modules.scheduling.domain.schemas import (
    AppointmentCancelRequest,
    AppointmentCreateRequest,
    AppointmentRescheduleRequest,
    AvailabilityQueryRequest,
    RequestedItemInput,
)
from app.modules.scheduling.services import SchedulingService
from app.modules.tenants.adapters.sqlalchemy_repo import (
    SqlAlchemyCustomerRepository,
    SqlAlchemyTenantRepository,
)
from app.shared.models import BusinessRuleError, NotFoundError, SlotConflictError
from app.shared.schemas import (
    ChannelCredentials,
    ChannelSenderPort,
    FlowLaunchPayload,
    ListRow,
    ListSection,
    ReplyButton,
    RespostaRica,
)

FlowStep = Literal[
    "idle",
    "select_services",
    "add_more_or_continue",
    "select_professional",
    "select_date",
    "select_slot",
    "confirm_booking",
    "select_appointment_to_cancel",
    "select_appointment_to_reschedule",
]

STATE_TTL_SECONDS = 1800

AgentRunner = Callable[
    [AgentDeps, str | None, tuple[bytes, str] | None],
    Awaitable[AgentTurnOutput],
]


class DraftServiceItem(BaseModel):
    service_id: str
    professional_id: str | None = None


class ConversationState(BaseModel):
    """Deterministic booking/cancellation draft stored in Redis."""

    step: FlowStep = "idle"
    items: list[DraftServiceItem] = Field(default_factory=list)
    current_item_index: int = 0
    selected_date: str | None = None
    selected_starts_at: str | None = None
    reschedule_appointment_id: str | None = None


@dataclass(slots=True)
class OrchestratorResult:
    """Result of processing a debounced customer batch."""

    conversation_id: uuid.UUID
    handoff_active: bool = False
    responses: list[RespostaRica] = field(default_factory=list)


def handoff_redis_key(tenant_id: uuid.UUID, customer_phone: str) -> str:
    return f"handoff:{tenant_id}:{customer_phone}"


def state_redis_key(tenant_id: uuid.UUID, customer_phone: str) -> str:
    return f"conv_state:{tenant_id}:{customer_phone}"


def _format_brl(cents: int) -> str:
    return f"R$ {cents / 100:.2f}".replace(".", ",")


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return f"{text[: max_len - 1]}…"


class ConversationOrchestrator:
    """Hybrid orchestrator pairing deterministic transactional flows with Pydantic AI."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        redis: Redis,
        settings: Settings,
        channel_sender: ChannelSenderPort | None = None,
        credentials: ChannelCredentials | None = None,
        llm_model: Model | KnownModelName | str | None = None,
        agent_runner: AgentRunner | None = None,
    ) -> None:
        self._session = session
        self._redis = redis
        self._settings = settings
        self._sender = channel_sender
        self._credentials = credentials
        self._llm_model: Model | KnownModelName | str = llm_model or settings.llm_model
        self._agent_runner = agent_runner

        self._tenants = SqlAlchemyTenantRepository(session)
        self._customers = SqlAlchemyCustomerRepository(session)
        self._catalog = CatalogService(session)
        self._scheduling = SchedulingService(session)
        self._conversations = SqlAlchemyConversationRepository(session)

    # ------------------------------------------------------------------
    # Redis Handoff & State Management
    # ------------------------------------------------------------------

    async def is_handoff_active(self, tenant_id: uuid.UUID, customer_phone: str) -> bool:
        val = await self._redis.get(handoff_redis_key(tenant_id, customer_phone))
        return val is not None

    async def activate_handoff(
        self,
        tenant_id: uuid.UUID,
        customer_phone: str,
        *,
        conversation: Conversation | None = None,
        ttl_seconds: int | None = None,
    ) -> datetime:
        ttl = ttl_seconds or self._settings.handoff_ttl_seconds
        until = datetime.now(tz=UTC) + timedelta(seconds=ttl)
        await self._redis.set(handoff_redis_key(tenant_id, customer_phone), "1", ex=ttl)
        if conversation is not None:
            conversation.status = "handoff"
            conversation.handoff_until = until
        return until

    async def deactivate_handoff(
        self,
        tenant_id: uuid.UUID,
        customer_phone: str,
        *,
        conversation: Conversation | None = None,
    ) -> None:
        await self._redis.delete(handoff_redis_key(tenant_id, customer_phone))
        if conversation is not None:
            conversation.status = "active"
            conversation.handoff_until = None

    async def load_state(self, tenant_id: uuid.UUID, customer_phone: str) -> ConversationState:
        raw = await self._redis.get(state_redis_key(tenant_id, customer_phone))
        if not raw:
            return ConversationState()
        try:
            return ConversationState.model_validate(orjson.loads(raw))
        except Exception:
            return ConversationState()

    async def save_state(
        self,
        tenant_id: uuid.UUID,
        customer_phone: str,
        state: ConversationState,
    ) -> None:
        key = state_redis_key(tenant_id, customer_phone)
        if state.step == "idle":
            await self._redis.delete(key)
            return
        await self._redis.set(
            key,
            orjson.dumps(state.model_dump(mode="json")).decode("utf-8"),
            ex=STATE_TTL_SECONDS,
        )

    # ------------------------------------------------------------------
    # Main Entrypoint
    # ------------------------------------------------------------------

    async def handle_batch(
        self,
        batch: DebouncedBatch,
        *,
        now: datetime | None = None,
    ) -> OrchestratorResult:
        primary = batch.primary
        tenant_id = primary.tenant_id
        phone = primary.customer_phone
        resolved_now = now or datetime.now(tz=UTC)

        customer = await self._customers.get_or_create(
            tenant_id,
            phone=phone,
            name=primary.customer_name,
        )
        conversation = await self._conversations.get_or_create_conversation(
            tenant_id,
            customer_id=customer.id,
            channel=primary.channel,
        )

        # Persist inbound message(s) first so the dashboard always sees them
        for msg in batch.messages:
            await self._conversations.add_message(
                tenant_id,
                conversation,
                direction="inbound",
                sender_type="customer",
                kind=msg.kind,
                content=msg.text or msg.action_title,
                external_message_id=msg.message_id,
                payload_json=msg.model_dump(mode="json"),
            )

        # 1. Human handoff check: stay completely silent when active
        if await self.is_handoff_active(tenant_id, phone):
            if conversation.status != "handoff":
                conversation.status = "handoff"
            await self._session.commit()
            return OrchestratorResult(
                conversation_id=conversation.id,
                handoff_active=True,
                responses=[],
            )
        if conversation.status == "handoff":
            # Redis TTL expired -> automatically return conversation to active bot
            conversation.status = "active"
            conversation.handoff_until = None

        # 2. Unsupported media
        if primary.kind == "unsupported_media":
            reply = RespostaRica(
                kind="text",
                text=(
                    "No momento consigo entender apenas mensagens de texto, áudio ou cliques "
                    "nos botões. Pode me contar por texto ou áudio como posso ajudar?"
                ),
            )
            return await self._finalize(tenant_id, conversation, [reply])

        state = await self.load_state(tenant_id, phone)

        # 3. Template Quick Replies (from scheduled reminders)
        if primary.kind == "template_quick_reply" and primary.action_id:
            replies = await self._handle_template_quick_reply(
                tenant_id=tenant_id,
                phone=phone,
                action_id=primary.action_id,
                state=state,
                now=resolved_now,
            )
            return await self._finalize(tenant_id, conversation, replies)

        # 4. Native WhatsApp Flow response
        if primary.kind == "flow_response" and primary.flow_response_data is not None:
            replies = await self._handle_flow_response(
                tenant_id=tenant_id,
                customer_id=customer.id,
                phone=phone,
                data=primary.flow_response_data,
                now=resolved_now,
            )
            return await self._finalize(tenant_id, conversation, replies)

        # 5. Deterministic Interactive Buttons & Lists
        if primary.kind in {"interactive_button", "interactive_list"} and primary.action_id:
            replies = await self._handle_interactive_action(
                tenant_id=tenant_id,
                customer_id=customer.id,
                phone=phone,
                conversation=conversation,
                action_id=primary.action_id,
                state=state,
                now=resolved_now,
            )
            return await self._finalize(tenant_id, conversation, replies)

        # 6. Free Text or Audio -> Pydantic AI Agent (preserving any active booking draft!)
        audio_payload: tuple[bytes, str] | None = None
        if primary.kind == "audio" and primary.media is not None:
            if self._sender is not None and self._credentials is not None:
                audio_payload = await self._sender.download_media(
                    media_id=primary.media.media_id,
                    credentials=self._credentials,
                )
            else:
                reply = RespostaRica(
                    kind="text",
                    text=(
                        "Não consegui carregar seu áudio agora. "
                        "Pode enviar sua mensagem por texto, por favor?"
                    ),
                )
                return await self._finalize(tenant_id, conversation, [reply])

        recent_msgs = await self._conversations.list_recent_messages(
            tenant_id,
            conversation.id,
            limit=12,
        )
        context_prompt = await build_tenant_context_prompt(
            self._session,
            tenant_id,
            recent_messages=recent_msgs[:-1],  # exclude current turn already in prompt
        )
        active_flow_note = (
            f"etapa atual: {state.step}, serviços selecionados: {len(state.items)}"
            if state.step != "idle"
            else None
        )
        deps = AgentDeps(
            session=self._session,
            tenant_id=tenant_id,
            customer_id=customer.id,
            customer_phone=phone,
            tenant_context_prompt=context_prompt,
            active_flow_note=active_flow_note,
        )

        if self._agent_runner is not None:
            turn_output = await self._agent_runner(deps, batch.combined_text, audio_payload)
        else:
            turn_output = await run_agent_turn(
                deps=deps,
                model=self._llm_model,
                text=batch.combined_text,
                audio=audio_payload,
            )

        replies = await self._handle_agent_output(
            tenant_id=tenant_id,
            customer_id=customer.id,
            phone=phone,
            conversation=conversation,
            output=turn_output,
            state=state,
            now=resolved_now,
        )
        return await self._finalize(
            tenant_id,
            conversation,
            replies,
            handoff_active=(turn_output.intent == "request_human"),
        )

    async def _finalize(
        self,
        tenant_id: uuid.UUID,
        conversation: Conversation,
        responses: list[RespostaRica],
        *,
        handoff_active: bool = False,
    ) -> OrchestratorResult:
        for resp in responses:
            content = resp.text or (resp.flow.body_text if resp.flow else None)
            await self._conversations.add_message(
                tenant_id,
                conversation,
                direction="outbound",
                sender_type="bot",
                kind=resp.kind,
                content=content,
                payload_json=resp.model_dump(mode="json"),
            )
        await self._session.commit()
        return OrchestratorResult(
            conversation_id=conversation.id,
            handoff_active=handoff_active,
            responses=responses,
        )

    # ------------------------------------------------------------------
    # LLM Intent Dispatch
    # ------------------------------------------------------------------

    async def _handle_agent_output(
        self,
        *,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        phone: str,
        conversation: Conversation,
        output: AgentTurnOutput,
        state: ConversationState,
        now: datetime,
    ) -> list[RespostaRica]:
        if output.intent == "request_human":
            await self.activate_handoff(tenant_id, phone, conversation=conversation)
            await self.save_state(tenant_id, phone, ConversationState())
            return [
                RespostaRica(
                    kind="text",
                    text=(
                        output.reply_text
                        or "Entendi! Já chamei um atendente humano para continuar por aqui."
                    ),
                )
            ]

        if output.intent == "start_booking":
            flow_resp = self._maybe_build_whatsapp_flow(tenant_id, phone, output.reply_text)
            if flow_resp is not None:
                return [flow_resp]

            new_state = ConversationState(
                step="select_services",
                items=[
                    DraftServiceItem(service_id=str(sid)) for sid in output.suggested_service_ids
                ],
                selected_date=output.suggested_date,
            )
            if new_state.items:
                new_state.step = "add_more_or_continue"
                await self.save_state(tenant_id, phone, new_state)
                return [
                    RespostaRica(
                        kind="reply_buttons",
                        text=(
                            output.reply_text or "Serviço selecionado! Deseja adicionar mais algum?"
                        ),
                        buttons=[
                            ReplyButton(id="svc_more:done", title="Continuar"),
                            ReplyButton(id="svc_more:add", title="Adicionar serviço"),
                            ReplyButton(id="confirm:cancel", title="Cancelar"),
                        ],
                    )
                ]
            await self.save_state(tenant_id, phone, new_state)
            return [await self._prompt_select_service(tenant_id, intro=output.reply_text)]

        if output.intent in {"list_appointments", "cancel_appointment", "reschedule_appointment"}:
            return [
                await self._prompt_customer_appointments(
                    tenant_id=tenant_id,
                    customer_id=customer_id,
                    phone=phone,
                    mode=output.intent,
                    intro=output.reply_text,
                )
            ]

        # answer_faq: preserve any active booking state untouched!
        return [RespostaRica(kind="text", text=output.reply_text)]

    def _maybe_build_whatsapp_flow(
        self,
        tenant_id: uuid.UUID,
        phone: str,
        intro_text: str | None,
    ) -> RespostaRica | None:
        """If the tenant channel has a configured WhatsApp Flow, prefer it as primary UX."""
        if self._credentials is None or not self._credentials.whatsapp_flow_id:
            return None
        flow_token = f"{tenant_id}:{phone}:{uuid.uuid4().hex[:8]}"
        return RespostaRica(
            kind="flow",
            flow=FlowLaunchPayload(
                flow_id=self._credentials.whatsapp_flow_id,
                flow_cta="Agendar horário",
                body_text=intro_text or "Toque no botão abaixo para escolher serviço, data e hora.",
                flow_token=flow_token,
                initial_screen="BOOKING_SELECT",
            ),
        )

    # ------------------------------------------------------------------
    # Template Quick Replies (Reminders) & Flow Response
    # ------------------------------------------------------------------

    async def _handle_template_quick_reply(
        self,
        *,
        tenant_id: uuid.UUID,
        phone: str,
        action_id: str,
        state: ConversationState,
        now: datetime,
    ) -> list[RespostaRica]:
        if action_id.startswith("CONFIRM_APPT:"):
            appt_id = uuid.UUID(action_id.split(":", 1)[1])
            try:
                appt = await self._scheduling.confirm_appointment(tenant_id, appt_id)
                tenant = await self._tenants.get_by_id(tenant_id)
                tz = ZoneInfo(tenant.timezone if tenant else "America/Sao_Paulo")
                when = appt.starts_at.astimezone(tz).strftime("%d/%m às %H:%M")
                return [
                    RespostaRica(
                        kind="text",
                        text=f"Presença confirmada para {when}! Te esperamos lá.",
                    )
                ]
            except (NotFoundError, BusinessRuleError) as exc:
                return [RespostaRica(kind="text", text=exc.message)]

        if action_id.startswith("CANCEL_APPT:"):
            appt_id = uuid.UUID(action_id.split(":", 1)[1])
            return await self._execute_cancel(tenant_id, appt_id, now=now)

        if action_id.startswith("RESCHEDULE_APPT:"):
            appt_id = action_id.split(":", 1)[1]
            state = ConversationState(
                step="select_date",
                reschedule_appointment_id=appt_id,
            )
            await self.save_state(tenant_id, phone, state)
            return [await self._prompt_select_date(tenant_id, state=state, now=now)]

        return [
            RespostaRica(
                kind="text",
                text="Recebi sua resposta! Como posso ajudar?",
            )
        ]

    async def _handle_flow_response(
        self,
        *,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        phone: str,
        data: dict[str, object],
        now: datetime,
    ) -> list[RespostaRica]:
        raw_starts_at = data.get("starts_at")
        raw_service_ids = data.get("service_ids") or (
            [data["service_id"]] if data.get("service_id") else []
        )
        raw_prof_id = data.get("professional_id")
        if not isinstance(raw_starts_at, str) or not isinstance(raw_service_ids, list):
            return [
                RespostaRica(
                    kind="text",
                    text="Não recebi todos os dados do agendamento. Vamos tentar novamente!",
                )
            ]

        prof_uuid = (
            uuid.UUID(str(raw_prof_id)) if raw_prof_id and str(raw_prof_id) != "any" else None
        )
        items = [
            RequestedItemInput(service_id=uuid.UUID(str(sid)), professional_id=prof_uuid)
            for sid in raw_service_ids
        ]
        try:
            appt = await self._scheduling.create_appointment(
                tenant_id,
                AppointmentCreateRequest(
                    customer_id=customer_id,
                    starts_at=datetime.fromisoformat(raw_starts_at),
                    items=items,
                ),
                now=now,
            )
        except (SlotConflictError, BusinessRuleError, NotFoundError) as exc:
            return [
                RespostaRica(
                    kind="reply_buttons",
                    text=f"Ops: {exc.message}. Deseja escolher outro horário?",
                    buttons=[
                        ReplyButton(id="menu:book", title="Escolher horário"),
                        ReplyButton(id="menu:human", title="Falar com humano"),
                    ],
                )
            ]

        await self.save_state(tenant_id, phone, ConversationState())
        tenant = await self._tenants.get_by_id(tenant_id)
        tz = ZoneInfo(tenant.timezone if tenant else "America/Sao_Paulo")
        when = appt.starts_at.astimezone(tz).strftime("%d/%m/%Y às %H:%M")
        return [
            RespostaRica(
                kind="text",
                text=(
                    f"Agendamento confirmado para {when}! "
                    f"Total: {_format_brl(appt.total_price_cents)}."
                ),
            )
        ]

    # ------------------------------------------------------------------
    # Deterministic Interactive Buttons / Lists State Machine
    # ------------------------------------------------------------------

    async def _handle_interactive_action(
        self,
        *,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        phone: str,
        conversation: Conversation,
        action_id: str,
        state: ConversationState,
        now: datetime,
    ) -> list[RespostaRica]:
        if action_id == "menu:human":
            await self.activate_handoff(tenant_id, phone, conversation=conversation)
            await self.save_state(tenant_id, phone, ConversationState())
            return [
                RespostaRica(
                    kind="text",
                    text="Certo! Vou transferir você para um atendente humano agora mesmo.",
                )
            ]

        if action_id == "confirm:cancel":
            await self.save_state(tenant_id, phone, ConversationState())
            return [
                RespostaRica(
                    kind="text",
                    text="Tudo bem! Fluxo cancelado. Precisando, é só chamar.",
                )
            ]

        if action_id == "menu:book":
            state = ConversationState(step="select_services")
            await self.save_state(tenant_id, phone, state)
            return [await self._prompt_select_service(tenant_id)]

        if action_id == "menu:appointments":
            return [
                await self._prompt_customer_appointments(
                    tenant_id=tenant_id,
                    customer_id=customer_id,
                    phone=phone,
                    mode="list_appointments",
                )
            ]

        if action_id.startswith("svc:"):
            svc_id = action_id.split(":", 1)[1]
            state.items.append(DraftServiceItem(service_id=svc_id))
            state.step = "add_more_or_continue"
            await self.save_state(tenant_id, phone, state)
            return [
                RespostaRica(
                    kind="reply_buttons",
                    text="Serviço adicionado! Deseja incluir mais algum serviço neste atendimento?",
                    buttons=[
                        ReplyButton(id="svc_more:done", title="Continuar"),
                        ReplyButton(id="svc_more:add", title="Adicionar serviço"),
                        ReplyButton(id="confirm:cancel", title="Cancelar"),
                    ],
                )
            ]

        if action_id == "svc_more:add":
            state.step = "select_services"
            await self.save_state(tenant_id, phone, state)
            return [
                await self._prompt_select_service(
                    tenant_id,
                    intro="Qual serviço deseja adicionar?",
                )
            ]

        if action_id == "svc_more:done":
            if not state.items:
                return [await self._prompt_select_service(tenant_id)]
            state.current_item_index = 0
            state.step = "select_professional"
            await self.save_state(tenant_id, phone, state)
            return [await self._prompt_select_professional(tenant_id, state)]

        if action_id.startswith("prof:"):
            chosen_prof = action_id.split(":", 1)[1]
            if state.current_item_index < len(state.items):
                state.items[state.current_item_index].professional_id = (
                    None if chosen_prof == "any" else chosen_prof
                )
                state.current_item_index += 1

            if state.current_item_index < len(state.items):
                await self.save_state(tenant_id, phone, state)
                return [await self._prompt_select_professional(tenant_id, state)]

            if state.selected_date:
                state.step = "select_slot"
                await self.save_state(tenant_id, phone, state)
                return [await self._prompt_select_slot(tenant_id, state, now=now)]

            state.step = "select_date"
            await self.save_state(tenant_id, phone, state)
            return [await self._prompt_select_date(tenant_id, state=state, now=now)]

        if action_id.startswith("date:"):
            state.selected_date = action_id.split(":", 1)[1]
            state.step = "select_slot"
            await self.save_state(tenant_id, phone, state)
            return [await self._prompt_select_slot(tenant_id, state, now=now)]

        if action_id.startswith("slot:"):
            state.selected_starts_at = action_id.split(":", 1)[1]
            state.step = "confirm_booking"
            await self.save_state(tenant_id, phone, state)
            return [await self._prompt_confirm_booking(tenant_id, state)]

        if action_id == "confirm:yes":
            return await self._execute_booking_confirmation(
                tenant_id=tenant_id,
                customer_id=customer_id,
                phone=phone,
                state=state,
                now=now,
            )

        if action_id.startswith("cancel_appt:"):
            appt_id = uuid.UUID(action_id.split(":", 1)[1])
            await self.save_state(tenant_id, phone, ConversationState())
            return await self._execute_cancel(tenant_id, appt_id, now=now)

        if action_id.startswith("resched_appt:"):
            appt_id = action_id.split(":", 1)[1]
            state = ConversationState(
                step="select_date",
                reschedule_appointment_id=appt_id,
            )
            await self.save_state(tenant_id, phone, state)
            return [await self._prompt_select_date(tenant_id, state=state, now=now)]

        return [
            RespostaRica(
                kind="reply_buttons",
                text="Como posso ajudar você hoje?",
                buttons=[
                    ReplyButton(id="menu:book", title="Agendar horário"),
                    ReplyButton(id="menu:appointments", title="Meus agendamentos"),
                    ReplyButton(id="menu:human", title="Falar com humano"),
                ],
            )
        ]

    # ------------------------------------------------------------------
    # Interactive UI Builders & Transactional Executors
    # ------------------------------------------------------------------

    async def _prompt_select_service(
        self,
        tenant_id: uuid.UUID,
        *,
        intro: str | None = None,
    ) -> RespostaRica:
        services = await self._catalog.list_services(tenant_id, active_only=True)
        if not services:
            return RespostaRica(
                kind="text",
                text="No momento não há serviços disponíveis para agendamento.",
            )
        rows = [
            ListRow(
                id=f"svc:{svc.id}",
                title=_truncate(svc.name, 24),
                description=_truncate(
                    f"{_format_brl(svc.price_cents)} • {svc.duration_minutes} min",
                    72,
                ),
            )
            for svc in services[:10]
        ]
        return RespostaRica(
            kind="interactive_list",
            text=intro or "Escolha o serviço que você gostaria de agendar:",
            list_button_label="Ver serviços",
            list_sections=[ListSection(title="Serviços", rows=rows)],
        )

    async def _prompt_select_professional(
        self,
        tenant_id: uuid.UUID,
        state: ConversationState,
    ) -> RespostaRica:
        current = state.items[state.current_item_index]
        service_uuid = uuid.UUID(current.service_id)
        services = await self._catalog.list_services(tenant_id, active_only=True)
        svc_name = next((s.name for s in services if s.id == service_uuid), "o serviço")

        professionals = await self._catalog.list_professionals(tenant_id, active_only=True)
        eligible = [p for p in professionals if service_uuid in p.service_ids]

        rows = [
            ListRow(
                id="prof:any",
                title="Sem preferência",
                description="Primeiro profissional disponível",
            )
        ]
        for prof in eligible[:9]:
            rows.append(
                ListRow(
                    id=f"prof:{prof.id}",
                    title=_truncate(prof.name, 24),
                    description=_truncate(prof.bio, 72) if prof.bio else None,
                )
            )
        return RespostaRica(
            kind="interactive_list",
            text=f"Com qual profissional você prefere fazer *{svc_name}*?",
            list_button_label="Profissionais",
            list_sections=[ListSection(title="Escolha o profissional", rows=rows)],
        )

    async def _resolve_state_items(
        self,
        tenant_id: uuid.UUID,
        state: ConversationState,
    ) -> list[RequestedItemInput]:
        if state.items:
            return [
                RequestedItemInput(
                    service_id=uuid.UUID(item.service_id),
                    professional_id=uuid.UUID(item.professional_id)
                    if item.professional_id
                    else None,
                )
                for item in state.items
            ]
        if state.reschedule_appointment_id:
            appts = await self._scheduling.list_appointments(tenant_id)
            target = next(
                (a for a in appts if str(a.id) == state.reschedule_appointment_id),
                None,
            )
            if target is not None:
                return [
                    RequestedItemInput(
                        service_id=item.service_id,
                        professional_id=item.professional_id,
                    )
                    for item in target.items
                ]
        return []

    async def _prompt_select_date(
        self,
        tenant_id: uuid.UUID,
        *,
        state: ConversationState,
        now: datetime,
    ) -> RespostaRica:
        tenant = await self._tenants.get_by_id(tenant_id)
        tz = ZoneInfo(tenant.timezone if tenant else "America/Sao_Paulo")
        today = now.astimezone(tz).date()
        requested_items = await self._resolve_state_items(tenant_id, state)

        rows: list[ListRow] = []
        weekday_names = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")
        for offset in range(14):
            candidate_date = today + timedelta(days=offset)
            if requested_items:
                slots = await self._scheduling.get_availability(
                    tenant_id,
                    AvailabilityQueryRequest(target_date=candidate_date, items=requested_items),
                    now=now,
                )
                if not slots:
                    continue
                desc = f"{len(slots)} horário(s) disponível(is)"
            else:
                desc = None

            label = f"{weekday_names[candidate_date.weekday()]} {candidate_date.strftime('%d/%m')}"
            rows.append(
                ListRow(
                    id=f"date:{candidate_date.isoformat()}",
                    title=label,
                    description=desc,
                )
            )
            if len(rows) >= 7:
                break

        if not rows:
            return RespostaRica(
                kind="reply_buttons",
                text="Não encontrei horários disponíveis nos próximos 14 dias.",
                buttons=[
                    ReplyButton(id="menu:human", title="Falar com humano"),
                    ReplyButton(id="confirm:cancel", title="Cancelar"),
                ],
            )
        return RespostaRica(
            kind="interactive_list",
            text="Escolha o melhor dia para o seu atendimento:",
            list_button_label="Escolher data",
            list_sections=[ListSection(title="Datas disponíveis", rows=rows)],
        )

    async def _prompt_select_slot(
        self,
        tenant_id: uuid.UUID,
        state: ConversationState,
        *,
        now: datetime,
    ) -> RespostaRica:
        assert state.selected_date is not None
        target_date = date.fromisoformat(state.selected_date)
        requested_items = await self._resolve_state_items(tenant_id, state)
        slots = await self._scheduling.get_availability(
            tenant_id,
            AvailabilityQueryRequest(target_date=target_date, items=requested_items),
            now=now,
        )
        if not slots:
            return RespostaRica(
                kind="reply_buttons",
                text="Não há horários livres nessa data. Deseja escolher outro dia?",
                buttons=[
                    ReplyButton(id="menu:book", title="Outro dia"),
                    ReplyButton(id="menu:human", title="Falar com humano"),
                ],
            )
        rows = [
            ListRow(
                id=f"slot:{slot.starts_at.isoformat()}",
                title=slot.starts_at.strftime("%H:%M"),
                description=f"Término previsto às {slot.ends_at.strftime('%H:%M')}",
            )
            for slot in slots[:10]
        ]
        return RespostaRica(
            kind="interactive_list",
            text=f"Horários livres em {target_date.strftime('%d/%m/%Y')}:",
            list_button_label="Ver horários",
            list_sections=[ListSection(title="Horários", rows=rows)],
        )

    async def _prompt_confirm_booking(
        self,
        tenant_id: uuid.UUID,
        state: ConversationState,
    ) -> RespostaRica:
        assert state.selected_starts_at is not None
        tenant = await self._tenants.get_by_id(tenant_id)
        tz = ZoneInfo(tenant.timezone if tenant else "America/Sao_Paulo")
        when = datetime.fromisoformat(state.selected_starts_at).astimezone(tz)
        requested_items = await self._resolve_state_items(tenant_id, state)
        services = await self._catalog.list_services(tenant_id)
        svc_map = {s.id: s for s in services}

        svc_names = [svc_map[i.service_id].name for i in requested_items if i.service_id in svc_map]
        total_cents = sum(
            svc_map[i.service_id].price_cents for i in requested_items if i.service_id in svc_map
        )
        action_label = "remarcação" if state.reschedule_appointment_id else "agendamento"
        summary = (
            f"Confirma seu {action_label}?\n"
            f"• Serviços: {', '.join(svc_names)}\n"
            f"• Data/hora: {when.strftime('%d/%m/%Y às %H:%M')}\n"
            f"• Total: {_format_brl(total_cents)}"
        )
        return RespostaRica(
            kind="reply_buttons",
            text=summary,
            buttons=[
                ReplyButton(id="confirm:yes", title="Confirmar"),
                ReplyButton(id="confirm:cancel", title="Cancelar"),
            ],
        )

    async def _execute_booking_confirmation(
        self,
        *,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        phone: str,
        state: ConversationState,
        now: datetime,
    ) -> list[RespostaRica]:
        if not state.selected_starts_at:
            return [await self._prompt_select_service(tenant_id)]

        starts_at = datetime.fromisoformat(state.selected_starts_at)
        requested_items = await self._resolve_state_items(tenant_id, state)
        try:
            if state.reschedule_appointment_id:
                appt = await self._scheduling.reschedule_appointment(
                    tenant_id,
                    uuid.UUID(state.reschedule_appointment_id),
                    AppointmentRescheduleRequest(
                        new_starts_at=starts_at,
                        items=requested_items or None,
                        enforce_policy=True,
                    ),
                    now=now,
                )
            else:
                appt = await self._scheduling.create_appointment(
                    tenant_id,
                    AppointmentCreateRequest(
                        customer_id=customer_id,
                        starts_at=starts_at,
                        items=requested_items,
                    ),
                    now=now,
                )
        except SlotConflictError:
            state.step = "select_slot"
            await self.save_state(tenant_id, phone, state)
            fresh_slots = await self._prompt_select_slot(tenant_id, state, now=now)
            return [
                RespostaRica(
                    kind="text",
                    text="Esse horário acabou de ser reservado por outro cliente!",
                ),
                fresh_slots,
            ]
        except BusinessRuleError as exc:
            await self.save_state(tenant_id, phone, ConversationState())
            return [
                RespostaRica(
                    kind="reply_buttons",
                    text=exc.message,
                    buttons=[ReplyButton(id="menu:human", title="Falar com humano")],
                )
            ]

        await self.save_state(tenant_id, phone, ConversationState())
        tenant = await self._tenants.get_by_id(tenant_id)
        tz = ZoneInfo(tenant.timezone if tenant else "America/Sao_Paulo")
        when = appt.starts_at.astimezone(tz).strftime("%d/%m/%Y às %H:%M")
        return [
            RespostaRica(
                kind="text",
                text=(
                    f"Pronto! Seu agendamento está confirmado para {when}. "
                    f"Valor total: {_format_brl(appt.total_price_cents)}."
                ),
            )
        ]

    async def _prompt_customer_appointments(
        self,
        *,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        phone: str,
        mode: Literal["list_appointments", "cancel_appointment", "reschedule_appointment"],
        intro: str | None = None,
    ) -> RespostaRica:
        appts = await self._scheduling.list_appointments(tenant_id, customer_id=customer_id)
        active = [a for a in appts if a.status in {"scheduled", "confirmed"}]
        if not active:
            return RespostaRica(
                kind="reply_buttons",
                text=intro or "Você não possui agendamentos ativos no momento.",
                buttons=[ReplyButton(id="menu:book", title="Agendar horário")],
            )

        tenant = await self._tenants.get_by_id(tenant_id)
        tz = ZoneInfo(tenant.timezone if tenant else "America/Sao_Paulo")
        prefix = "resched_appt" if mode == "reschedule_appointment" else "cancel_appt"
        rows = [
            ListRow(
                id=f"{prefix}:{a.id}",
                title=a.starts_at.astimezone(tz).strftime("%d/%m às %H:%M"),
                description=f"{_format_brl(a.total_price_cents)} • {a.status}",
            )
            for a in active[:10]
        ]
        prompt_text = intro or (
            "Qual agendamento você deseja remarcar?"
            if mode == "reschedule_appointment"
            else "Selecione um agendamento para cancelar:"
        )
        return RespostaRica(
            kind="interactive_list",
            text=prompt_text,
            list_button_label="Agendamentos",
            list_sections=[ListSection(title="Seus agendamentos", rows=rows)],
        )

    async def _execute_cancel(
        self,
        tenant_id: uuid.UUID,
        appointment_id: uuid.UUID,
        *,
        now: datetime,
    ) -> list[RespostaRica]:
        try:
            await self._scheduling.cancel_appointment(
                tenant_id,
                appointment_id,
                AppointmentCancelRequest(reason="Cancelado pelo cliente", enforce_policy=True),
                now=now,
            )
        except BusinessRuleError as exc:
            return [
                RespostaRica(
                    kind="reply_buttons",
                    text=f"{exc.message} Se precisar de ajuda, fale com nossa equipe:",
                    buttons=[ReplyButton(id="menu:human", title="Falar com humano")],
                )
            ]
        except NotFoundError:
            return [RespostaRica(kind="text", text="Não encontrei esse agendamento.")]

        return [
            RespostaRica(
                kind="reply_buttons",
                text="Agendamento cancelado com sucesso!",
                buttons=[ReplyButton(id="menu:book", title="Novo agendamento")],
            )
        ]
