import logging
from typing import Any

from fastapi import Request
from taskiq import TaskiqDepends

from app.config import Settings
from app.modules.conversation.debounce import DebouncedBatch, MessageDebouncer
from app.shared.broker import broker
from app.shared.redis import get_redis
from app.shared.schemas import MensagemCanonica

logger = logging.getLogger(__name__)


async def dispatch_debounced_batch(batch: DebouncedBatch) -> dict[str, Any]:
    """Phase 3 hook for processing a consolidated batch (connected to orchestrator in Phase 4)."""
    primary = batch.primary
    logger.info(
        "Debounced batch ready: tenant=%s customer=%s count=%d kind=%s",
        primary.tenant_id,
        primary.customer_phone,
        len(batch.messages),
        primary.kind,
    )
    return {
        "status": "debounced",
        "tenant_id": str(primary.tenant_id),
        "customer_phone": primary.customer_phone,
        "message_count": len(batch.messages),
        "combined_text": batch.combined_text,
    }


@broker.task(task_name="conversation.ingest_canonical_message")
async def ingest_canonical_message_task(
    payload: dict[str, Any],
    request: Request = TaskiqDepends(),
) -> dict[str, Any]:
    """Ingest a canonical message, apply Redis debouncing, and dispatch to the orchestrator."""
    message = MensagemCanonica.model_validate(payload)
    settings: Settings = request.app.state.settings
    redis = await get_redis(request)

    debouncer = MessageDebouncer(redis, window_seconds=settings.debounce_window_seconds)
    batch = await debouncer.collect(message)
    if batch is None:
        return {"status": "superseded", "message_id": message.message_id}

    return await dispatch_debounced_batch(batch)
