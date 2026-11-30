import hashlib
import hmac
import logging
from typing import Annotated

import orjson
from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import ValidationError

from app.channels.whatsapp.adapter import WhatsAppChannelAdapter
from app.channels.whatsapp.flows import (
    EncryptedFlowRequest,
    FlowDecryptionError,
    decrypt_flow_request,
    encrypt_flow_response,
    handle_flow_action,
    resolve_flows_private_key,
)
from app.channels.whatsapp.schemas import WhatsAppWebhookPayload
from app.config import Settings
from app.modules.conversation.tasks import ingest_canonical_message_task
from app.modules.tenants.adapters.sqlalchemy_repo import SqlAlchemyTenantChannelRepository
from app.shared.db import DbSession
from app.shared.redis import RedisClient

logger = logging.getLogger(__name__)
whatsapp_router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp"])


def verify_meta_signature(raw_body: bytes, signature_header: str | None, app_secret: str) -> bool:
    """Validate Meta's X-Hub-Signature-256 header using constant-time HMAC-SHA256."""
    if not app_secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    provided_digest = signature_header.removeprefix("sha256=").strip()
    expected_digest = hmac.new(
        key=app_secret.encode("utf-8"),
        msg=raw_body,
        digestmod=hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected_digest, provided_digest)


@whatsapp_router.get("", response_class=PlainTextResponse)
async def verify_webhook(
    request: Request,
    hub_mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    hub_verify_token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    hub_challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> PlainTextResponse:
    """Handle Meta's webhook subscription verification handshake."""
    settings: Settings = request.app.state.settings
    expected_token = settings.whatsapp_verify_token.get_secret_value()
    if (
        hub_mode == "subscribe"
        and hub_challenge is not None
        and hub_verify_token is not None
        and expected_token
        and hmac.compare_digest(hub_verify_token, expected_token)
    ):
        return PlainTextResponse(content=hub_challenge, status_code=status.HTTP_200_OK)

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Webhook verification failed",
    )


@whatsapp_router.post("", status_code=status.HTTP_200_OK)
async def receive_webhook(
    request: Request,
    db: DbSession,
    redis: RedisClient,
    x_hub_signature_256: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
) -> dict[str, int | str]:
    """Verify HMAC signature, deduplicate by wamid in Redis, enqueue on Taskiq, return 200 OK."""
    settings: Settings = request.app.state.settings
    raw_body = await request.body()

    if not verify_meta_signature(
        raw_body,
        x_hub_signature_256,
        settings.whatsapp_app_secret.get_secret_value(),
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid X-Hub-Signature-256",
        )

    try:
        payload = WhatsAppWebhookPayload.model_validate(orjson.loads(raw_body))
    except (orjson.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed WhatsApp webhook payload",
        ) from exc

    channel_repo = SqlAlchemyTenantChannelRepository(db)
    adapter: WhatsAppChannelAdapter = request.app.state.channel_registry.get("whatsapp")

    enqueued = 0
    duplicates = 0

    for entry in payload.entry:
        for change in entry.changes:
            if change.field != "messages" or not change.value.messages:
                continue

            phone_number_id = change.value.metadata.phone_number_id
            tenant_channel = await channel_repo.get_by_external_account(
                "whatsapp",
                phone_number_id,
            )
            if tenant_channel is None:
                logger.warning(
                    "Ignoring webhook for unknown/inactive WhatsApp phone_number_id=%s",
                    phone_number_id,
                )
                continue

            canonical_messages = adapter.parse_incoming(
                payload=change.value,
                tenant_id=tenant_channel.tenant_id,
                channel_account_id=phone_number_id,
            )
            for msg in canonical_messages:
                wamid_key = f"wamid:{msg.message_id}"
                is_new = await redis.set(
                    wamid_key,
                    "1",
                    ex=settings.wamid_idempotency_ttl_seconds,
                    nx=True,
                )
                if not is_new:
                    duplicates += 1
                    continue

                await ingest_canonical_message_task.kiq(msg.model_dump(mode="json"))
                enqueued += 1

    return {"status": "accepted", "enqueued": enqueued, "duplicates": duplicates}


async def _process_encrypted_flow(
    *,
    request: Request,
    db: DbSession,
    x_hub_signature_256: str | None,
    phone_number_id: str | None = None,
) -> PlainTextResponse:
    settings: Settings = request.app.state.settings
    raw_body = await request.body()

    if not verify_meta_signature(
        raw_body,
        x_hub_signature_256,
        settings.whatsapp_app_secret.get_secret_value(),
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid X-Hub-Signature-256",
        )

    try:
        envelope = EncryptedFlowRequest.model_validate(orjson.loads(raw_body))
    except (orjson.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed encrypted WhatsApp Flow request",
        ) from exc

    channel_record = (
        await SqlAlchemyTenantChannelRepository(db).get_by_external_account(
            "whatsapp",
            phone_number_id,
        )
        if phone_number_id
        else None
    )

    try:
        pem, passphrase = resolve_flows_private_key(channel=channel_record, settings=settings)
        decrypted = decrypt_flow_request(envelope, private_key_pem=pem, passphrase=passphrase)
    except FlowDecryptionError as exc:
        logger.warning("WhatsApp Flow decryption failed: %s", exc)
        # HTTP 421 instructs Meta to refresh the endpoint's public key
        raise HTTPException(
            status_code=status.HTTP_421_MISDIRECTED_REQUEST,
            detail="Unable to decrypt Flow payload",
        ) from exc

    response_payload = await handle_flow_action(
        decrypted.payload,
        session=db,
        fallback_tenant_id=channel_record.tenant_id if channel_record else None,
    )
    encrypted_b64 = encrypt_flow_response(
        response_payload,
        aes_key=decrypted.aes_key,
        iv=decrypted.iv,
    )
    return PlainTextResponse(content=encrypted_b64, status_code=status.HTTP_200_OK)


@whatsapp_router.post("/flows", response_class=PlainTextResponse)
async def receive_whatsapp_flow(
    request: Request,
    db: DbSession,
    x_hub_signature_256: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
) -> PlainTextResponse:
    """Handle encrypted WhatsApp Flows data endpoint using global Tech Provider RSA key."""
    return await _process_encrypted_flow(
        request=request,
        db=db,
        x_hub_signature_256=x_hub_signature_256,
    )


@whatsapp_router.post("/flows/{phone_number_id}", response_class=PlainTextResponse)
async def receive_tenant_whatsapp_flow(
    phone_number_id: str,
    request: Request,
    db: DbSession,
    x_hub_signature_256: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
) -> PlainTextResponse:
    """Handle encrypted WhatsApp Flows data endpoint bound to a specific tenant channel."""
    return await _process_encrypted_flow(
        request=request,
        db=db,
        x_hub_signature_256=x_hub_signature_256,
        phone_number_id=phone_number_id,
    )
