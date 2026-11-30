import ast
import hashlib
import hmac
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx2
import orjson
from fastapi import FastAPI
from pydantic import SecretStr

from app.channels.whatsapp.adapter import WhatsAppChannelAdapter
from app.channels.whatsapp.client import WhatsAppCloudClient
from app.channels.whatsapp.router import verify_meta_signature
from app.channels.whatsapp.schemas import WhatsAppChangeValue
from app.config import Settings
from app.main import create_app
from app.shared.db import get_db_session
from app.shared.redis import get_redis


def _sign(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _sample_webhook_payload(
    *,
    phone_number_id: str = "100200300",
    wamid: str = "wamid.HBgMNTUxMTk5OTk5OTk5",
    msg_body: str = "Oi, quero agendar um corte",
) -> dict[str, object]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA_1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "5511999990000",
                                "phone_number_id": phone_number_id,
                            },
                            "contacts": [{"wa_id": "5511988887777", "profile": {"name": "Rafael"}}],
                            "messages": [
                                {
                                    "id": wamid,
                                    "from": "5511988887777",
                                    "timestamp": "1732900000",
                                    "type": "text",
                                    "text": {"body": msg_body},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def test_verify_meta_signature_helper() -> None:
    body = b'{"hello":"world"}'
    secret = "my_app_secret"
    valid_sig = _sign(body, secret)

    assert verify_meta_signature(body, valid_sig, secret) is True
    assert verify_meta_signature(body, "sha256=deadbeef", secret) is False
    assert verify_meta_signature(body, None, secret) is False
    assert verify_meta_signature(body, valid_sig, "") is False


async def test_webhook_get_verification_handshake() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        whatsapp_verify_token=SecretStr("verify_secret_123"),
    )
    fastapi_app: FastAPI = create_app(settings=settings)
    async with fastapi_app.router.lifespan_context(fastapi_app):
        transport = httpx2.ASGITransport(app=fastapi_app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as client:
            ok = await client.get(
                "/webhooks/whatsapp",
                params={
                    "hub.mode": "subscribe",
                    "hub.verify_token": "verify_secret_123",
                    "hub.challenge": "challenge_999",
                },
            )
            assert ok.status_code == 200
            assert ok.text == "challenge_999"

            bad = await client.get(
                "/webhooks/whatsapp",
                params={
                    "hub.mode": "subscribe",
                    "hub.verify_token": "wrong",
                    "hub.challenge": "challenge_999",
                },
            )
            assert bad.status_code == 403


async def test_webhook_post_hmac_and_wamid_idempotency() -> None:
    app_secret = "meta_app_secret_xyz"
    tenant_id = uuid.uuid4()
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        whatsapp_app_secret=SecretStr(app_secret),
    )
    fastapi_app = create_app(settings=settings)

    seen_keys: set[str] = set()

    class _FakeRedis:
        async def set(
            self,
            key: str,
            _value: str,
            *,
            ex: int | None = None,
            nx: bool = False,
        ) -> bool:
            assert ex == settings.wamid_idempotency_ttl_seconds
            if nx and key in seen_keys:
                return False
            seen_keys.add(key)
            return True

    fake_redis = _FakeRedis()
    fake_channel = SimpleNamespace(tenant_id=tenant_id, external_account_id="100200300")
    mock_db = AsyncMock()

    async def override_db() -> AsyncIterator[AsyncMock]:
        yield mock_db

    async def override_redis() -> _FakeRedis:
        return fake_redis

    fastapi_app.dependency_overrides[get_db_session] = override_db
    fastapi_app.dependency_overrides[get_redis] = override_redis

    raw_body = orjson.dumps(_sample_webhook_payload())

    async with fastapi_app.router.lifespan_context(fastapi_app):
        transport = httpx2.ASGITransport(app=fastapi_app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Invalid signature -> 403
            bad_sig = await client.post(
                "/webhooks/whatsapp",
                content=raw_body,
                headers={"X-Hub-Signature-256": "sha256=invalid"},
            )
            assert bad_sig.status_code == 403

            with (
                patch(
                    "app.channels.whatsapp.router.SqlAlchemyTenantChannelRepository.get_by_external_account",
                    new=AsyncMock(return_value=fake_channel),
                ),
                patch(
                    "app.channels.whatsapp.router.ingest_canonical_message_task.kiq",
                    new=AsyncMock(),
                ) as mock_kiq,
            ):
                # First delivery -> enqueues 1 message
                resp1 = await client.post(
                    "/webhooks/whatsapp",
                    content=raw_body,
                    headers={"X-Hub-Signature-256": _sign(raw_body, app_secret)},
                )
                assert resp1.status_code == 200
                assert resp1.json() == {"status": "accepted", "enqueued": 1, "duplicates": 0}
                assert mock_kiq.await_count == 1

                # Duplicate delivery with same wamid -> ignored!
                resp2 = await client.post(
                    "/webhooks/whatsapp",
                    content=raw_body,
                    headers={"X-Hub-Signature-256": _sign(raw_body, app_secret)},
                )
                assert resp2.status_code == 200
                assert resp2.json() == {"status": "accepted", "enqueued": 0, "duplicates": 1}
                assert mock_kiq.await_count == 1


def test_adapter_parses_all_supported_whatsapp_message_types() -> None:
    tenant_id = uuid.uuid4()
    adapter = WhatsAppChannelAdapter(
        WhatsAppCloudClient(httpx2.AsyncClient(), graph_base_url="https://graph.facebook.com/v22.0")
    )

    change_value = WhatsAppChangeValue.model_validate(
        {
            "messaging_product": "whatsapp",
            "metadata": {"phone_number_id": "100200300"},
            "contacts": [{"wa_id": "5511988887777", "profile": {"name": "Maria"}}],
            "messages": [
                {
                    "id": "wamid.1",
                    "from": "5511988887777",
                    "timestamp": "1732900001",
                    "type": "interactive",
                    "interactive": {
                        "type": "button_reply",
                        "button_reply": {"id": "btn_confirm", "title": "Confirmar"},
                    },
                },
                {
                    "id": "wamid.2",
                    "from": "5511988887777",
                    "timestamp": "1732900002",
                    "type": "interactive",
                    "interactive": {
                        "type": "list_reply",
                        "list_reply": {"id": "svc_1", "title": "Corte"},
                    },
                },
                {
                    "id": "wamid.3",
                    "from": "5511988887777",
                    "timestamp": "1732900003",
                    "type": "interactive",
                    "interactive": {
                        "type": "nfm_reply",
                        "nfm_reply": {
                            "response_json": '{"date":"2026-12-08","slot":"14:00"}',
                            "body": "Sent",
                        },
                    },
                },
                {
                    "id": "wamid.4",
                    "from": "5511988887777",
                    "timestamp": "1732900004",
                    "type": "button",
                    "button": {"payload": "CONFIRM_APPT:123", "text": "Confirmar presença"},
                },
                {
                    "id": "wamid.5",
                    "from": "5511988887777",
                    "timestamp": "1732900005",
                    "type": "audio",
                    "audio": {"id": "media_99", "mime_type": "audio/ogg; codecs=opus"},
                },
                {
                    "id": "wamid.6",
                    "from": "5511988887777",
                    "timestamp": "1732900006",
                    "type": "image",
                    "image": {"id": "img_1", "caption": "Foto referência"},
                },
            ],
        }
    )

    parsed = adapter.parse_incoming(
        payload=change_value,
        tenant_id=tenant_id,
        channel_account_id="100200300",
    )
    assert [m.kind for m in parsed] == [
        "interactive_button",
        "interactive_list",
        "flow_response",
        "template_quick_reply",
        "audio",
        "unsupported_media",
    ]
    assert parsed[0].action_id == "btn_confirm"
    assert parsed[1].action_id == "svc_1"
    assert parsed[2].flow_response_data == {"date": "2026-12-08", "slot": "14:00"}
    assert parsed[3].action_id == "CONFIRM_APPT:123"
    assert parsed[4].media is not None and parsed[4].media.media_id == "media_99"
    assert parsed[5].text == "Foto referência"
    assert all(m.customer_name == "Maria" for m in parsed)


def test_modules_never_import_channels() -> None:
    """Enforce the Rule of Gold: nothing inside src/app/modules/ may import src/app/channels/."""
    modules_dir = Path("src/app/modules")
    violations: list[str] = []

    for py_file in modules_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "app.channels" or alias.name.startswith("app.channels."):
                        violations.append(f"{py_file}: import {alias.name}")
            elif (
                isinstance(node, ast.ImportFrom)
                and node.module
                and (node.module == "app.channels" or node.module.startswith("app.channels."))
            ):
                violations.append(f"{py_file}: from {node.module} import ...")

    assert violations == []
