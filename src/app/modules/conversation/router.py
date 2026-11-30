import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.modules.conversation.repository import SqlAlchemyConversationRepository
from app.modules.conversation.state_machine import ConversationOrchestrator
from app.modules.tenants.adapters.sqlalchemy_repo import (
    SqlAlchemyCustomerRepository,
    SqlAlchemyTenantChannelRepository,
)
from app.modules.tenants.services import CurrentUser
from app.shared.db import DbSession
from app.shared.models import NotFoundError
from app.shared.redis import RedisClient
from app.shared.schemas import ChannelKind, ChannelRegistryPort, RespostaRica
from app.shared.security import resolve_channel_credentials

conversation_router = APIRouter(prefix="/conversations", tags=["conversations"])


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    customer_id: uuid.UUID
    channel: str
    status: str
    handoff_until: datetime | None
    last_message_at: datetime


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


@conversation_router.get("", response_model=list[ConversationResponse])
async def list_conversations(
    current_user: CurrentUser,
    db: DbSession,
    conv_status: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ConversationResponse]:
    repo = SqlAlchemyConversationRepository(db)
    rows = await repo.list_conversations(current_user.tenant_id, status=conv_status, limit=limit)
    return [ConversationResponse.model_validate(c) for c in rows]


@conversation_router.get("/{conversation_id}/messages", response_model=list[MessageResponse])
async def list_conversation_messages(
    conversation_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[MessageResponse]:
    repo = SqlAlchemyConversationRepository(db)
    conv = await repo.get_by_id(current_user.tenant_id, conversation_id)
    if conv is None:
        raise NotFoundError("Conversation not found")
    msgs = await repo.list_recent_messages(current_user.tenant_id, conv.id, limit=limit)
    return [MessageResponse.model_validate(m) for m in msgs]


@conversation_router.post(
    "/{customer_phone}/handoff",
    response_model=HandoffStatusResponse,
)
async def enable_handoff(
    customer_phone: str,
    payload: HandoffEnableRequest,
    current_user: CurrentUser,
    request: Request,
    db: DbSession,
    redis: RedisClient,
) -> HandoffStatusResponse:
    repo = SqlAlchemyConversationRepository(db)
    found = await repo.get_by_customer_phone(current_user.tenant_id, customer_phone)
    conversation = found[1] if found else None

    orchestrator = ConversationOrchestrator(
        session=db,
        redis=redis,
        settings=request.app.state.settings,
    )
    until = await orchestrator.activate_handoff(
        current_user.tenant_id,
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


@conversation_router.delete(
    "/{customer_phone}/handoff",
    response_model=HandoffStatusResponse,
)
async def disable_handoff(
    customer_phone: str,
    current_user: CurrentUser,
    request: Request,
    db: DbSession,
    redis: RedisClient,
) -> HandoffStatusResponse:
    repo = SqlAlchemyConversationRepository(db)
    found = await repo.get_by_customer_phone(current_user.tenant_id, customer_phone)
    conversation = found[1] if found else None

    orchestrator = ConversationOrchestrator(
        session=db,
        redis=redis,
        settings=request.app.state.settings,
    )
    await orchestrator.deactivate_handoff(
        current_user.tenant_id,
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
    current_user: CurrentUser,
    request: Request,
    db: DbSession,
    redis: RedisClient,
) -> MessageResponse:
    """Send an outbound human-agent reply from the dashboard and enable handoff."""
    customers = SqlAlchemyCustomerRepository(db)
    conv_repo = SqlAlchemyConversationRepository(db)
    channels_repo = SqlAlchemyTenantChannelRepository(db)

    customer = await customers.get_or_create(current_user.tenant_id, phone=customer_phone)
    conversation = await conv_repo.get_or_create_conversation(
        current_user.tenant_id,
        customer_id=customer.id,
        channel=payload.channel,
    )

    orchestrator = ConversationOrchestrator(
        session=db,
        redis=redis,
        settings=request.app.state.settings,
    )
    await orchestrator.activate_handoff(
        current_user.tenant_id,
        customer_phone,
        conversation=conversation,
    )

    tenant_channels = await channels_repo.list_by_tenant(current_user.tenant_id)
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
        current_user.tenant_id,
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
