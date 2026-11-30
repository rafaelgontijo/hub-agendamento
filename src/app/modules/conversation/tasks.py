import logging
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from taskiq import TaskiqDepends

from app.config import Settings
from app.modules.conversation.debounce import DebouncedBatch, MessageDebouncer
from app.modules.conversation.state_machine import ConversationOrchestrator
from app.modules.tenants.adapters.sqlalchemy_repo import SqlAlchemyTenantChannelRepository
from app.shared.broker import broker
from app.shared.redis import get_redis
from app.shared.schemas import ChannelRegistryPort, MensagemCanonica
from app.shared.security import resolve_channel_credentials

logger = logging.getLogger(__name__)


async def dispatch_debounced_batch(
    batch: DebouncedBatch,
    *,
    session: AsyncSession,
    request: Request,
) -> dict[str, Any]:
    """Run the hybrid orchestrator and deliver all resulting RespostaRica messages."""
    primary = batch.primary
    settings: Settings = request.app.state.settings
    redis = await get_redis(request)
    registry: ChannelRegistryPort = request.app.state.channel_registry
    sender = registry.get(primary.channel)

    channel_record = await SqlAlchemyTenantChannelRepository(session).get_by_external_account(
        primary.channel,
        primary.channel_account_id,
    )
    if channel_record is None:
        logger.warning(
            "Channel account not found during dispatch: channel=%s account=%s",
            primary.channel,
            primary.channel_account_id,
        )
        return {"status": "channel_not_found"}

    credentials = resolve_channel_credentials(
        channel_type=primary.channel,
        external_account_id=channel_record.external_account_id,
        access_token_encrypted=channel_record.access_token_encrypted,
        whatsapp_flow_id=channel_record.whatsapp_flow_id,
        settings=settings,
    )

    orchestrator = ConversationOrchestrator(
        session=session,
        redis=redis,
        settings=settings,
        channel_sender=sender,
        credentials=credentials,
    )
    result = await orchestrator.handle_batch(batch)

    sent_ids: list[str | None] = []
    if not result.handoff_active or result.responses:
        for response in result.responses:
            sent_id = await sender.send_response(
                recipient_phone=primary.customer_phone,
                response=response,
                credentials=credentials,
            )
            sent_ids.append(sent_id)

    return {
        "status": "handoff" if result.handoff_active else "processed",
        "conversation_id": str(result.conversation_id),
        "sent_count": len(sent_ids),
    }


@broker.task(task_name="conversation.ingest_canonical_message")
async def ingest_canonical_message_task(
    payload: dict[str, Any],
    request: Request = TaskiqDepends(),
) -> dict[str, Any]:
    """Ingest a canonical message, apply Redis debouncing, and run hybrid orchestration."""
    message = MensagemCanonica.model_validate(payload)
    settings: Settings = request.app.state.settings
    redis = await get_redis(request)

    debouncer = MessageDebouncer(redis, window_seconds=settings.debounce_window_seconds)
    batch = await debouncer.collect(message)
    if batch is None:
        return {"status": "superseded", "message_id": message.message_id}

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        return await dispatch_debounced_batch(batch, session=session, request=request)
