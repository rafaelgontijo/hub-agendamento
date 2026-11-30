import uuid
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, model_validator

ChannelKind = Literal["whatsapp", "instagram", "google_business"]
MessageKind = Literal[
    "text",
    "interactive_button",
    "interactive_list",
    "template_quick_reply",
    "flow_response",
    "audio",
    "unsupported_media",
]


class MediaAttachment(BaseModel):
    """Channel-agnostic reference to a binary media asset (e.g. voice note audio)."""

    media_id: str
    mime_type: str
    sha256: str | None = None
    caption: str | None = None


class MensagemCanonica(BaseModel):
    """Channel-agnostic inbound message contract passed from channels to modules."""

    message_id: str
    tenant_id: uuid.UUID
    channel: ChannelKind
    channel_account_id: str
    customer_phone: str
    customer_name: str | None = None
    kind: MessageKind
    text: str | None = None
    action_id: str | None = None
    action_title: str | None = None
    flow_response_data: dict[str, Any] | None = None
    media: MediaAttachment | None = None
    timestamp: datetime


class ReplyButton(BaseModel):
    """Quick reply button (WhatsApp allows up to 3 buttons, titles <= 20 chars)."""

    id: str = Field(min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=20)


class ListRow(BaseModel):
    """Selectable option inside an interactive list section."""

    id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=24)
    description: str | None = Field(default=None, max_length=72)


class ListSection(BaseModel):
    """Section grouping rows inside an interactive list."""

    title: str = Field(min_length=1, max_length=24)
    rows: list[ListRow] = Field(min_length=1, max_length=10)


class TemplatePayload(BaseModel):
    """Approved template message payload (used for out-of-window reminders)."""

    name: str = Field(min_length=1, max_length=512)
    language_code: str = "pt_BR"
    body_parameters: list[str] = Field(default_factory=list)
    button_payloads: list[str] = Field(default_factory=list)


class FlowLaunchPayload(BaseModel):
    """Payload to launch a native interactive Flow (e.g. WhatsApp Flows)."""

    flow_id: str = Field(min_length=1, max_length=128)
    flow_cta: str = Field(min_length=1, max_length=20)
    body_text: str = Field(min_length=1, max_length=1024)
    flow_token: str = Field(min_length=1, max_length=256)
    header_text: str | None = Field(default=None, max_length=60)
    footer_text: str | None = Field(default=None, max_length=60)
    initial_screen: str | None = None
    initial_data: dict[str, Any] | None = None
    mode: Literal["draft", "published"] = "published"


class RespostaRica(BaseModel):
    """Channel-agnostic outbound rich response contract produced by business modules."""

    kind: Literal["text", "reply_buttons", "interactive_list", "template", "flow"] = "text"
    text: str | None = None
    header_text: str | None = Field(default=None, max_length=60)
    footer_text: str | None = Field(default=None, max_length=60)
    buttons: list[ReplyButton] = Field(default_factory=list)
    list_button_label: str | None = Field(default=None, max_length=20)
    list_sections: list[ListSection] = Field(default_factory=list)
    template: TemplatePayload | None = None
    flow: FlowLaunchPayload | None = None

    @model_validator(mode="after")
    def validate_variant_fields(self) -> RespostaRica:
        if self.kind == "text" and not self.text:
            raise ValueError("text response requires non-empty text")
        if self.kind == "reply_buttons":
            if not self.text:
                raise ValueError("reply_buttons response requires body text")
            if not (1 <= len(self.buttons) <= 3):
                raise ValueError("reply_buttons requires between 1 and 3 buttons")
        if self.kind == "interactive_list":
            if not self.text or not self.list_button_label:
                raise ValueError("interactive_list requires text and list_button_label")
            if not self.list_sections:
                raise ValueError("interactive_list requires at least one section")
        if self.kind == "template" and self.template is None:
            raise ValueError("template response requires template payload")
        if self.kind == "flow" and self.flow is None:
            raise ValueError("flow response requires flow payload")
        return self


class ChannelCredentials(BaseModel):
    """Resolved runtime credentials for sending messages on a tenant channel."""

    channel_type: ChannelKind
    external_account_id: str
    access_token: str
    whatsapp_flow_id: str | None = None


class ChannelSenderPort(Protocol):
    """Channel-agnostic outbound port used by modules without importing channels/*."""

    async def send_response(
        self,
        *,
        recipient_phone: str,
        response: RespostaRica,
        credentials: ChannelCredentials,
    ) -> str | None: ...

    async def download_media(
        self,
        *,
        media_id: str,
        credentials: ChannelCredentials,
    ) -> tuple[bytes, str]: ...

    async def mark_as_read(
        self,
        *,
        message_id: str,
        credentials: ChannelCredentials,
    ) -> None: ...


class ChannelRegistryPort(Protocol):
    """Lookup port for resolving outbound senders by channel type."""

    def get(self, channel_type: ChannelKind) -> ChannelSenderPort: ...
