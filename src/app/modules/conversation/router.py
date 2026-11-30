import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.modules.auth.services import CurrentTenantId
from app.modules.conversation.repository import SqlAlchemyConversationRepository
from app.modules.conversation.state_machine import ConversationOrchestrator
from app.modules.tenants.adapters.sqlalchemy_repo import (
    SqlAlchemyCustomerRepository,
    SqlAlchemyTenantChannelRepository,
)
from app.shared.db import DbSession
from app.shared.models import NotFoundError
from app.shared.redis import RedisClient
from app.shared.schemas import ChannelKind, ChannelRegistryPort, RespostaRica
from app.shared.security import resolve_channel_credentials

conversation_router = APIRouter(prefix="/app/handoffs", tags=["app-handoffs"])


class HandoffConversationResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str | None = None
    customer_phone: str
    channel: str
    status: str
    handoff_until: datetime | None
    last_message_at: datetime
    last_message_preview: str | None = None


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    direction: str
    sender_type: str
    external_message_id: str | None
    kind: str
    content: str | None
    created_at: datetime


class HandoffEnableRequest(BaseModel):
    ttl_seconds: int | None = Field(default=None, ge=60, le=86400)


class HandoffStatusResponse(BaseModel):
    customer_phone: str
    handoff_active: bool
    handoff_until: datetime | None = None


class HumanMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4096)
    channel: ChannelKind = "whatsapp"


@conversation_router.get("", response_model=list[HandoffConversationResponse])
async def list_handoffs(
    tenant_id: CurrentTenantId,
    db: DbSession,
    include_all: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[HandoffConversationResponse]:
    """List paused conversations awaiting human support (or all conversations if include_all)."""
    repo = SqlAlchemyConversationRepository(db)
    customers = await SqlAlchemyCustomerRepository(db).list_by_tenant(tenant_id)
    customer_map = {c.id: c for c in customers}

    rows = await repo.list_conversations(
        tenant_id,
        status=None if include_all else "handoff",
        limit=limit,
    )
    results: list[HandoffConversationResponse] = []
    for conv in rows:
        customer = customer_map.get(conv.customer_id)
        if customer is None:
            continue
        recent = await repo.list_recent_messages(tenant_id, conv.id, limit=1)
        preview = recent[-1].content if recent else None
        results.append(
            HandoffConversationResponse(
                id=conv.id,
                tenant_id=conv.tenant_id,
                customer_id=conv.customer_id,
                customer_name=customer.name,
                customer_phone=customer.phone,
                channel=conv.channel,
                status=conv.status,
                handoff_until=conv.handoff_until,
                last_message_at=conv.last_message_at,
                last_message_preview=preview,
            )
        )
    return results


@conversation_router.get("/{conversation_id}/messages", response_model=list[MessageResponse])
async def list_handoff_messages(
    conversation_id: uuid.UUID,
    tenant_id: CurrentTenantId,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[MessageResponse]:
    repo = SqlAlchemyConversationRepository(db)
    conv = await repo.get_by_id(tenant_id, conversation_id)
    if conv is None:
        raise NotFoundError("Conversation not found")
    msgs = await repo.list_recent_messages(tenant_id, conv.id, limit=limit)
    return [MessageResponse.model_validate(m) for m in msgs]


@conversation_router.post(
    "/{customer_phone}/pause",
    response_model=HandoffStatusResponse,
)
async def pause_bot_for_customer(
    customer_phone: str,
    payload: HandoffEnableRequest,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
    redis: RedisClient,
) -> HandoffStatusResponse:
    """Pause the bot and mark the customer's conversation as awaiting human attention."""
    repo = SqlAlchemyConversationRepository(db)
    found = await repo.get_by_customer_phone(tenant_id, customer_phone)
    conversation = found[1] if found else None

    orchestrator = ConversationOrchestrator(
        session=db,
        redis=redis,
        settings=request.app.state.settings,
    )
    until = await orchestrator.activate_handoff(
        tenant_id,
        customer_phone,
        conversation=conversation,
        ttl_seconds=payload.ttl_seconds,
    )
    await db.commit()
    return HandoffStatusResponse(
        customer_phone=customer_phone,
        handoff_active=True,
        handoff_until=until,
    )


@conversation_router.post(
    "/{customer_phone}/resume",
    response_model=HandoffStatusResponse,
)
async def resume_bot_for_customer(
    customer_phone: str,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
    redis: RedisClient,
) -> HandoffStatusResponse:
    """Return conversation control back to the bot by removing the Redis handoff flag."""
    repo = SqlAlchemyConversationRepository(db)
    found = await repo.get_by_customer_phone(tenant_id, customer_phone)
    conversation = found[1] if found else None

    orchestrator = ConversationOrchestrator(
        session=db,
        redis=redis,
        settings=request.app.state.settings,
    )
    await orchestrator.deactivate_handoff(
        tenant_id,
        customer_phone,
        conversation=conversation,
    )
    await db.commit()
    return HandoffStatusResponse(
        customer_phone=customer_phone,
        handoff_active=False,
        handoff_until=None,
    )


@conversation_router.post(
    "/{customer_phone}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def send_human_message(
    customer_phone: str,
    payload: HumanMessageRequest,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
    redis: RedisClient,
) -> MessageResponse:
    """Send an outbound human-agent reply from the panel and keep handoff active."""
    customers = SqlAlchemyCustomerRepository(db)
    conv_repo = SqlAlchemyConversationRepository(db)
    channels_repo = SqlAlchemyTenantChannelRepository(db)

    customer = await customers.get_or_create(tenant_id, phone=customer_phone)
    conversation = await conv_repo.get_or_create_conversation(
        tenant_id,
        customer_id=customer.id,
        channel=payload.channel,
    )

    orchestrator = ConversationOrchestrator(
        session=db,
        redis=redis,
        settings=request.app.state.settings,
    )
    await orchestrator.activate_handoff(
        tenant_id,
        customer_phone,
        conversation=conversation,
    )

    tenant_channels = await channels_repo.list_by_tenant(tenant_id)
    active_channel = next(
        (ch for ch in tenant_channels if ch.channel_type == payload.channel and ch.is_active),
        None,
    )
    external_id: str | None = None
    if active_channel is not None:
        creds = resolve_channel_credentials(
            channel_type=payload.channel,
            external_account_id=active_channel.external_account_id,
            access_token_encrypted=active_channel.access_token_encrypted,
            whatsapp_flow_id=active_channel.whatsapp_flow_id,
            settings=request.app.state.settings,
        )
        registry: ChannelRegistryPort = request.app.state.channel_registry
        sender = registry.get(payload.channel)
        external_id = await sender.send_response(
            recipient_phone=customer_phone,
            response=RespostaRica(kind="text", text=payload.text),
            credentials=creds,
        )

    msg = await conv_repo.add_message(
        tenant_id,
        conversation,
        direction="outbound",
        sender_type="human",
        kind="text",
        content=payload.text,
        external_message_id=external_id,
    )
    await db.commit()
    await db.refresh(msg)
    return MessageResponse.model_validate(msg)
