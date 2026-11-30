from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class WhatsAppProfile(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None


class WhatsAppContact(BaseModel):
    model_config = ConfigDict(extra="ignore")
    wa_id: str
    profile: WhatsAppProfile | None = None


class WhatsAppMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore")
    display_phone_number: str | None = None
    phone_number_id: str


class WhatsAppText(BaseModel):
    model_config = ConfigDict(extra="ignore")
    body: str


class WhatsAppButtonReply(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    title: str


class WhatsAppListReply(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    title: str
    description: str | None = None


class WhatsAppNfmReply(BaseModel):
    model_config = ConfigDict(extra="ignore")
    response_json: str
    body: str | None = None
    name: str | None = None


class WhatsAppInteractive(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: str
    button_reply: WhatsAppButtonReply | None = None
    list_reply: WhatsAppListReply | None = None
    nfm_reply: WhatsAppNfmReply | None = None


class WhatsAppTemplateButton(BaseModel):
    model_config = ConfigDict(extra="ignore")
    payload: str
    text: str


class WhatsAppAudio(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    mime_type: str = "audio/ogg"
    sha256: str | None = None
    voice: bool | None = None


class WhatsAppMediaCaption(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str | None = None
    mime_type: str | None = None
    caption: str | None = None


class WhatsAppMessage(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str
    from_: str = Field(alias="from")
    timestamp: str
    type: str
    text: WhatsAppText | None = None
    interactive: WhatsAppInteractive | None = None
    button: WhatsAppTemplateButton | None = None
    audio: WhatsAppAudio | None = None
    image: WhatsAppMediaCaption | None = None
    video: WhatsAppMediaCaption | None = None
    document: WhatsAppMediaCaption | None = None


class WhatsAppChangeValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    messaging_product: str = "whatsapp"
    metadata: WhatsAppMetadata
    contacts: list[WhatsAppContact] = Field(default_factory=list)
    messages: list[WhatsAppMessage] = Field(default_factory=list)
    statuses: list[dict[str, Any]] = Field(default_factory=list)


class WhatsAppChange(BaseModel):
    model_config = ConfigDict(extra="ignore")

    field: str
    value: WhatsAppChangeValue


class WhatsAppEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    changes: list[WhatsAppChange] = Field(default_factory=list)


class WhatsAppWebhookPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    object: str
    entry: list[WhatsAppEntry] = Field(default_factory=list)
