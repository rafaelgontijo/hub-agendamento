import base64
import hashlib
import hmac
import os
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx2
import orjson
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.main import create_app
from app.modules.catalog.domain.models import Professional, ProfessionalService, Service
from app.modules.tenants.domain.models import Tenant, TenantBusinessHour
from app.shared.db import Base, create_db_engine, create_session_factory

INTEGRATION_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/hub_agendamento",
)
TZ = ZoneInfo("America/Sao_Paulo")


def _generate_rsa_keypair() -> tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    return private_key, private_key.public_key(), pem


def _meta_encrypt_request(
    payload: dict[str, Any],
    public_key: rsa.RSAPublicKey,
) -> tuple[bytes, bytes, bytes]:
    """Encrypt a JSON payload exactly like Meta's WhatsApp Flows runtime."""
    aes_key = os.urandom(16)
    iv = os.urandom(16)
    encrypted_data = AESGCM(aes_key).encrypt(iv, orjson.dumps(payload), associated_data=None)
    encrypted_aes_key = public_key.encrypt(
        aes_key,
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )
    envelope = {
        "encrypted_flow_data": base64.b64encode(encrypted_data).decode("ascii"),
        "encrypted_aes_key": base64.b64encode(encrypted_aes_key).decode("ascii"),
        "initial_vector": base64.b64encode(iv).decode("ascii"),
    }
    return orjson.dumps(envelope), aes_key, iv


def _meta_decrypt_response(b64_body: str, aes_key: bytes, iv: bytes) -> dict[str, Any]:
    """Decrypt the Flows endpoint response using the bit-flipped IV."""
    flipped_iv = bytes(byte ^ 0xFF for byte in iv)
    ciphertext = base64.b64decode(b64_body)
    plaintext = AESGCM(aes_key).decrypt(flipped_iv, ciphertext, associated_data=None)
    return orjson.loads(plaintext)


def _sign(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


@pytest.fixture
async def pg_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine: AsyncEngine = create_db_engine(INTEGRATION_DB_URL, pool_size=5, max_overflow=5)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL unavailable: {exc}")

    yield create_session_factory(engine)
    await engine.dispose()


async def test_whatsapp_flows_encrypted_roundtrip_ping_init_and_slots(
    pg_factory: async_sessionmaker[AsyncSession],
) -> None:
    _, public_key, private_pem = _generate_rsa_keypair()
    _, wrong_public_key, _ = _generate_rsa_keypair()
    app_secret = "flows_hmac_secret"

    # Seed tenant + service + professional
    async with pg_factory() as session:
        tenant = Tenant(
            name="Barbearia Flow",
            slug=f"flow-{uuid.uuid4().hex[:8]}",
            business_type="barbershop",
            timezone="America/Sao_Paulo",
            slot_step_minutes=30,
        )
        session.add(tenant)
        await session.flush()
        for weekday in range(7):
            session.add(
                TenantBusinessHour(
                    tenant_id=tenant.id,
                    day_of_week=weekday,
                    start_time=time(9, 0),
                    end_time=time(17, 0),
                )
            )
        service = Service(
            tenant_id=tenant.id,
            name="Corte Navalhado",
            price_cents=6000,
            duration_minutes=30,
            buffer_minutes=5,
        )
        prof = Professional(tenant_id=tenant.id, name="Marcos")
        session.add_all([service, prof])
        await session.flush()
        session.add(
            ProfessionalService(
                tenant_id=tenant.id,
                professional_id=prof.id,
                service_id=service.id,
            )
        )
        await session.commit()
        tenant_id, service_id = tenant.id, service.id

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="testing",
        database_url=INTEGRATION_DB_URL,
        whatsapp_app_secret=SecretStr(app_secret),
        whatsapp_flows_private_key_pem=SecretStr(private_pem),
    )
    fastapi_app = create_app(settings=settings)
    flow_token = f"{tenant_id}:5511999990000:nonce1"

    async with fastapi_app.router.lifespan_context(fastapi_app):
        transport = httpx2.ASGITransport(app=fastapi_app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Meta Health Check: ping
            raw_ping, aes_k, iv = _meta_encrypt_request(
                {"version": "3.0", "action": "ping"},
                public_key,
            )
            ping_resp = await client.post(
                "/webhooks/whatsapp/flows",
                content=raw_ping,
                headers={"X-Hub-Signature-256": _sign(raw_ping, app_secret)},
            )
            assert ping_resp.status_code == 200
            assert _meta_decrypt_response(ping_resp.text, aes_k, iv) == {
                "version": "3.0",
                "data": {"status": "active"},
            }

            # 2. INIT -> loads services, professionals, and 14 dates
            raw_init, aes_k, iv = _meta_encrypt_request(
                {"version": "3.0", "action": "INIT", "flow_token": flow_token},
                public_key,
            )
            init_resp = await client.post(
                "/webhooks/whatsapp/flows",
                content=raw_init,
                headers={"X-Hub-Signature-256": _sign(raw_init, app_secret)},
            )
            assert init_resp.status_code == 200
            init_data = _meta_decrypt_response(init_resp.text, aes_k, iv)
            assert init_data["screen"] == "BOOKING_SELECT"
            assert init_data["data"]["services"][0]["id"] == str(service_id)
            assert init_data["data"]["professionals"][0]["id"] == "any"
            assert len(init_data["data"]["dates"]) == 14

            # 3. data_exchange (fetch available slots for 3 days from now)
            target_date = (datetime.now(tz=TZ) + timedelta(days=3)).date().isoformat()
            raw_slots, aes_k, iv = _meta_encrypt_request(
                {
                    "version": "3.0",
                    "action": "data_exchange",
                    "screen": "BOOKING_SELECT",
                    "flow_token": flow_token,
                    "data": {
                        "service_ids": [str(service_id)],
                        "professional_id": "any",
                        "date": target_date,
                    },
                },
                public_key,
            )
            slots_resp = await client.post(
                "/webhooks/whatsapp/flows",
                content=raw_slots,
                headers={"X-Hub-Signature-256": _sign(raw_slots, app_secret)},
            )
            assert slots_resp.status_code == 200
            slots_data = _meta_decrypt_response(slots_resp.text, aes_k, iv)
            assert slots_data["data"]["has_slots"] is True
            first_slot = slots_data["data"]["slots"][0]["id"]

            # 4. data_exchange (submit chosen slot -> SUCCESS extension response)
            raw_submit, aes_k, iv = _meta_encrypt_request(
                {
                    "version": "3.0",
                    "action": "data_exchange",
                    "screen": "BOOKING_SELECT",
                    "flow_token": flow_token,
                    "data": {
                        "service_ids": [str(service_id)],
                        "professional_id": "any",
                        "starts_at": first_slot,
                    },
                },
                public_key,
            )
            submit_resp = await client.post(
                "/webhooks/whatsapp/flows",
                content=raw_submit,
                headers={"X-Hub-Signature-256": _sign(raw_submit, app_secret)},
            )
            assert submit_resp.status_code == 200
            submit_data = _meta_decrypt_response(submit_resp.text, aes_k, iv)
            assert submit_data["screen"] == "SUCCESS"
            params = submit_data["data"]["extension_message_response"]["params"]
            assert params["starts_at"] == first_slot
            assert params["service_ids"] == [str(service_id)]

            # 5. Wrong RSA key -> 421 Misdirected Request (triggers Meta key refresh)
            raw_wrong, _, _ = _meta_encrypt_request(
                {"version": "3.0", "action": "ping"},
                wrong_public_key,
            )
            wrong_resp = await client.post(
                "/webhooks/whatsapp/flows",
                content=raw_wrong,
                headers={"X-Hub-Signature-256": _sign(raw_wrong, app_secret)},
            )
            assert wrong_resp.status_code == 421
