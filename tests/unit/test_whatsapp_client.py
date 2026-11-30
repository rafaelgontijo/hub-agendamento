import uuid

import httpx2
import orjson
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.channels.whatsapp.adapter import WhatsAppChannelAdapter, resolve_whatsapp_credentials
from app.channels.whatsapp.client import WhatsAppCloudClient
from app.config import Settings
from app.modules.tenants.domain.models import TenantChannel
from app.shared.schemas import (
    ChannelCredentials,
    FlowLaunchPayload,
    ListRow,
    ListSection,
    ReplyButton,
    RespostaRica,
    TemplatePayload,
)
from app.shared.security import encrypt_secret


async def test_whatsapp_client_sends_rich_messages_and_downloads_media() -> None:
    captured: list[tuple[str, str, dict[str, object] | None, str | None]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        auth = request.headers.get("Authorization")
        body = orjson.loads(request.content) if request.content else None
        captured.append((request.method, str(request.url), body, auth))

        if request.url.path.endswith("/messages"):
            return httpx2.Response(200, json={"messages": [{"id": "wamid.out.1"}]})
        if request.url.path.endswith("/media_audio_1"):
            return httpx2.Response(
                200,
                json={
                    "url": "https://lookaside.fbsbx.com/audio/123",
                    "mime_type": "audio/ogg; codecs=opus",
                },
            )
        if str(request.url) == "https://lookaside.fbsbx.com/audio/123":
            return httpx2.Response(200, content=b"OGG_AUDIO_BYTES")
        return httpx2.Response(404)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http_client:
        wa_client = WhatsAppCloudClient(
            http_client,
            graph_base_url="https://graph.facebook.com/v22.0",
        )
        adapter = WhatsAppChannelAdapter(wa_client)
        creds = ChannelCredentials(
            channel_type="whatsapp",
            external_account_id="999888",
            access_token="TOKEN_ABC",
        )

        # 1. Text
        msg_id = await adapter.send_response(
            recipient_phone="5511999991111",
            response=RespostaRica(kind="text", text="Olá!"),
            credentials=creds,
        )
        assert msg_id == "wamid.out.1"
        assert captured[-1][2] == {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": "5511999991111",
            "type": "text",
            "text": {"preview_url": False, "body": "Olá!"},
        }
        assert captured[-1][3] == "Bearer TOKEN_ABC"

        # 2. Reply Buttons
        await adapter.send_response(
            recipient_phone="5511999991111",
            response=RespostaRica(
                kind="reply_buttons",
                text="Como posso ajudar?",
                header_text="Barbearia Alpha",
                buttons=[
                    ReplyButton(id="book", title="Agendar"),
                    ReplyButton(id="human", title="Falar com humano"),
                ],
            ),
            credentials=creds,
        )
        btn_payload = captured[-1][2]
        assert btn_payload is not None
        assert btn_payload["type"] == "interactive"
        assert btn_payload["interactive"]["type"] == "button"  # type: ignore[index]

        # 3. Interactive List
        await adapter.send_response(
            recipient_phone="5511999991111",
            response=RespostaRica(
                kind="interactive_list",
                text="Escolha o serviço:",
                list_button_label="Ver serviços",
                list_sections=[
                    ListSection(
                        title="Cabelo & Barba",
                        rows=[
                            ListRow(id="svc_1", title="Corte", description="R$ 50,00 - 30 min"),
                        ],
                    )
                ],
            ),
            credentials=creds,
        )
        list_payload = captured[-1][2]
        assert list_payload is not None
        assert list_payload["interactive"]["type"] == "list"  # type: ignore[index]

        # 4. Template with Quick Reply buttons
        await adapter.send_response(
            recipient_phone="5511999991111",
            response=RespostaRica(
                kind="template",
                template=TemplatePayload(
                    name="lembrete_agendamento",
                    body_parameters=["Rafael", "Amanhã às 14:00"],
                    button_payloads=["CONFIRM:appt-1", "CANCEL:appt-1"],
                ),
            ),
            credentials=creds,
        )
        tpl_payload = captured[-1][2]
        assert tpl_payload is not None
        assert tpl_payload["type"] == "template"
        components = tpl_payload["template"]["components"]  # type: ignore[index]
        assert len(components) == 3

        # 5. Flow launcher
        await adapter.send_response(
            recipient_phone="5511999991111",
            response=RespostaRica(
                kind="flow",
                flow=FlowLaunchPayload(
                    flow_id="flow_123",
                    flow_cta="Escolher horário",
                    body_text="Abra o calendário para selecionar data e hora.",
                    flow_token="tok_abc",
                    initial_screen="SELECT_DATE",
                ),
            ),
            credentials=creds,
        )
        flow_payload = captured[-1][2]
        assert flow_payload is not None
        assert flow_payload["interactive"]["type"] == "flow"  # type: ignore[index]

        # 6. Download audio binary
        content, mime = await adapter.download_media(
            media_id="media_audio_1",
            credentials=creds,
        )
        assert content == b"OGG_AUDIO_BYTES"
        assert mime == "audio/ogg; codecs=opus"


def test_resolve_whatsapp_credentials_prefers_tenant_token_with_env_fallback() -> None:
    fernet_key = Fernet.generate_key().decode("utf-8")
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        channel_encryption_key=SecretStr(fernet_key),
        whatsapp_access_token=SecretStr("GLOBAL_TECH_PROVIDER_TOKEN"),
    )

    ch_custom = TenantChannel(
        tenant_id=uuid.uuid4(),
        channel_type="whatsapp",
        external_account_id="111",
        access_token_encrypted=encrypt_secret("TENANT_SPECIFIC_TOKEN", fernet_key),
    )
    resolved_custom = resolve_whatsapp_credentials(ch_custom, settings)
    assert resolved_custom.access_token == "TENANT_SPECIFIC_TOKEN"

    ch_fallback = TenantChannel(
        tenant_id=uuid.uuid4(),
        channel_type="whatsapp",
        external_account_id="222",
        access_token_encrypted=None,
    )
    resolved_fallback = resolve_whatsapp_credentials(ch_fallback, settings)
    assert resolved_fallback.access_token == "GLOBAL_TECH_PROVIDER_TOKEN"
