import uuid
from datetime import UTC, datetime
from typing import Any

import orjson

from app.channels.whatsapp.client import WhatsAppCloudClient
from app.channels.whatsapp.schemas import WhatsAppChangeValue, WhatsAppMessage
from app.config import Settings
from app.modules.tenants.domain.models import TenantChannel
from app.shared.schemas import (
    ChannelCredentials,
    ChannelKind,
    MediaAttachment,
    MensagemCanonica,
    RespostaRica,
)
from app.shared.security import decrypt_secret


def resolve_whatsapp_credentials(
    channel: TenantChannel,
    settings: Settings,
) -> ChannelCredentials:
    """Resolve outbound WhatsApp access token (per-tenant encrypted or global Tech Provider)."""
    if channel.access_token_encrypted and settings.channel_encryption_key is not None:
        token = decrypt_secret(
            channel.access_token_encrypted,
            settings.channel_encryption_key.get_secret_value(),
        )
    else:
        token = settings.whatsapp_access_token.get_secret_value()

    return ChannelCredentials(
        channel_type="whatsapp",
        external_account_id=channel.external_account_id,
        access_token=token,
        whatsapp_flow_id=channel.whatsapp_flow_id,
    )


def _parse_timestamp(raw_ts: str) -> datetime:
    try:
        return datetime.fromtimestamp(int(raw_ts), tz=UTC)
    except ValueError:
        return datetime.now(tz=UTC)


def _message_to_canonical(
    msg: WhatsAppMessage,
    *,
    tenant_id: uuid.UUID,
    channel_account_id: str,
    customer_name: str | None,
) -> MensagemCanonica:
    ts = _parse_timestamp(msg.timestamp)

    if msg.type == "text" and msg.text is not None:
        return MensagemCanonica(
            message_id=msg.id,
            tenant_id=tenant_id,
            channel="whatsapp",
            channel_account_id=channel_account_id,
            customer_phone=msg.from_,
            customer_name=customer_name,
            kind="text",
            text=msg.text.body,
            timestamp=ts,
        )

    if msg.type == "interactive" and msg.interactive is not None:
        inter = msg.interactive
        if inter.type == "button_reply" and inter.button_reply is not None:
            return MensagemCanonica(
                message_id=msg.id,
                tenant_id=tenant_id,
                channel="whatsapp",
                channel_account_id=channel_account_id,
                customer_phone=msg.from_,
                customer_name=customer_name,
                kind="interactive_button",
                text=inter.button_reply.title,
                action_id=inter.button_reply.id,
                action_title=inter.button_reply.title,
                timestamp=ts,
            )
        if inter.type == "list_reply" and inter.list_reply is not None:
            return MensagemCanonica(
                message_id=msg.id,
                tenant_id=tenant_id,
                channel="whatsapp",
                channel_account_id=channel_account_id,
                customer_phone=msg.from_,
                customer_name=customer_name,
                kind="interactive_list",
                text=inter.list_reply.title,
                action_id=inter.list_reply.id,
                action_title=inter.list_reply.title,
                timestamp=ts,
            )
        if inter.type == "nfm_reply" and inter.nfm_reply is not None:
            parsed_flow: dict[str, Any] = {}
            try:
                loaded = orjson.loads(inter.nfm_reply.response_json)
                if isinstance(loaded, dict):
                    parsed_flow = loaded
            except orjson.JSONDecodeError:
                parsed_flow = {}
            return MensagemCanonica(
                message_id=msg.id,
                tenant_id=tenant_id,
                channel="whatsapp",
                channel_account_id=channel_account_id,
                customer_phone=msg.from_,
                customer_name=customer_name,
                kind="flow_response",
                text=inter.nfm_reply.body,
                flow_response_data=parsed_flow,
                timestamp=ts,
            )

    if msg.type == "button" and msg.button is not None:
        return MensagemCanonica(
            message_id=msg.id,
            tenant_id=tenant_id,
            channel="whatsapp",
            channel_account_id=channel_account_id,
            customer_phone=msg.from_,
            customer_name=customer_name,
            kind="template_quick_reply",
            text=msg.button.text,
            action_id=msg.button.payload,
            action_title=msg.button.text,
            timestamp=ts,
        )

    if msg.type == "audio" and msg.audio is not None:
        return MensagemCanonica(
            message_id=msg.id,
            tenant_id=tenant_id,
            channel="whatsapp",
            channel_account_id=channel_account_id,
            customer_phone=msg.from_,
            customer_name=customer_name,
            kind="audio",
            media=MediaAttachment(
                media_id=msg.audio.id,
                mime_type=msg.audio.mime_type,
                sha256=msg.audio.sha256,
            ),
            timestamp=ts,
        )

    caption = (
        (msg.image.caption if msg.image else None)
        or (msg.video.caption if msg.video else None)
        or (msg.document.caption if msg.document else None)
    )
    return MensagemCanonica(
        message_id=msg.id,
        tenant_id=tenant_id,
        channel="whatsapp",
        channel_account_id=channel_account_id,
        customer_phone=msg.from_,
        customer_name=customer_name,
        kind="unsupported_media",
        text=caption,
        timestamp=ts,
    )


class WhatsAppChannelAdapter:
    """Hexagonal ChannelAdapter translating Meta WhatsApp Cloud API <-> Canonical contracts."""

    channel_type: ChannelKind = "whatsapp"

    def __init__(self, client: WhatsAppCloudClient) -> None:
        self._client = client

    def parse_incoming(
        self,
        *,
        payload: Any,
        tenant_id: uuid.UUID,
        channel_account_id: str,
    ) -> list[MensagemCanonica]:
        value = (
            payload
            if isinstance(payload, WhatsAppChangeValue)
            else WhatsAppChangeValue.model_validate(payload)
        )
        names_by_wa_id = {
            contact.wa_id: contact.profile.name
            for contact in value.contacts
            if contact.profile is not None and contact.profile.name
        }
        return [
            _message_to_canonical(
                msg,
                tenant_id=tenant_id,
                channel_account_id=channel_account_id,
                customer_name=names_by_wa_id.get(msg.from_),
            )
            for msg in value.messages
        ]

    async def send_response(
        self,
        *,
        recipient_phone: str,
        response: RespostaRica,
        credentials: ChannelCredentials,
    ) -> str | None:
        if response.kind == "text":
            assert response.text is not None
            return await self._client.send_text(
                phone_number_id=credentials.external_account_id,
                access_token=credentials.access_token,
                to=recipient_phone,
                body=response.text,
            )

        if response.kind == "reply_buttons":
            assert response.text is not None
            return await self._client.send_reply_buttons(
                phone_number_id=credentials.external_account_id,
                access_token=credentials.access_token,
                to=recipient_phone,
                body=response.text,
                buttons=response.buttons,
                header_text=response.header_text,
                footer_text=response.footer_text,
            )

        if response.kind == "interactive_list":
            assert response.text is not None and response.list_button_label is not None
            return await self._client.send_interactive_list(
                phone_number_id=credentials.external_account_id,
                access_token=credentials.access_token,
                to=recipient_phone,
                body=response.text,
                button_label=response.list_button_label,
                sections=response.list_sections,
                header_text=response.header_text,
                footer_text=response.footer_text,
            )

        if response.kind == "template":
            assert response.template is not None
            return await self._client.send_template(
                phone_number_id=credentials.external_account_id,
                access_token=credentials.access_token,
                to=recipient_phone,
                template=response.template,
            )

        if response.kind == "flow":
            assert response.flow is not None
            return await self._client.send_flow(
                phone_number_id=credentials.external_account_id,
                access_token=credentials.access_token,
                to=recipient_phone,
                flow=response.flow,
            )

        raise ValueError(f"Unsupported response kind: {response.kind}")

    async def download_media(
        self,
        *,
        media_id: str,
        credentials: ChannelCredentials,
    ) -> tuple[bytes, str]:
        return await self._client.download_media(
            access_token=credentials.access_token,
            media_id=media_id,
        )

    async def mark_as_read(
        self,
        *,
        message_id: str,
        credentials: ChannelCredentials,
    ) -> None:
        await self._client.mark_as_read(
            phone_number_id=credentials.external_account_id,
            access_token=credentials.access_token,
            message_id=message_id,
        )
