import base64
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import orjson
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.catalog.services import CatalogService
from app.modules.scheduling.domain.schemas import AvailabilityQueryRequest, RequestedItemInput
from app.modules.scheduling.services import SchedulingService
from app.modules.tenants.adapters.sqlalchemy_repo import SqlAlchemyTenantRepository
from app.modules.tenants.domain.models import TenantChannel
from app.shared.security import decrypt_secret

_WEEKDAY_PT = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")


class FlowDecryptionError(Exception):
    """Raised when RSA-OAEP or AES-GCM decryption of a Meta Flow request fails."""


class EncryptedFlowRequest(BaseModel):
    """Encrypted envelope sent by Meta WhatsApp Flows endpoint."""

    encrypted_flow_data: str
    encrypted_aes_key: str
    initial_vector: str


@dataclass(frozen=True, slots=True)
class DecryptedFlowEnvelope:
    """Decrypted payload paired with the symmetric key and IV needed to encrypt the response."""

    payload: dict[str, Any]
    aes_key: bytes
    iv: bytes


def resolve_flows_private_key(
    *,
    channel: TenantChannel | None,
    settings: Settings,
) -> tuple[str, str | None]:
    """Resolve the RSA private key PEM (per-channel encrypted or global `.env` fallback)."""
    if (
        channel is not None
        and channel.flows_private_key_encrypted
        and settings.channel_encryption_key is not None
    ):
        fernet_key = settings.channel_encryption_key.get_secret_value()
        pem = decrypt_secret(channel.flows_private_key_encrypted, fernet_key)
        passphrase = (
            decrypt_secret(channel.flows_private_key_passphrase_encrypted, fernet_key)
            if channel.flows_private_key_passphrase_encrypted
            else None
        )
        return pem, passphrase

    if settings.whatsapp_flows_private_key_pem is None:
        raise FlowDecryptionError("WHATSAPP_FLOWS_PRIVATE_KEY_PEM is not configured")

    pem = settings.whatsapp_flows_private_key_pem.get_secret_value()
    if not pem.strip():
        raise FlowDecryptionError("WHATSAPP_FLOWS_PRIVATE_KEY_PEM is empty")

    passphrase = (
        settings.whatsapp_flows_private_key_passphrase.get_secret_value()
        if settings.whatsapp_flows_private_key_passphrase
        else None
    )
    return pem, passphrase or None


def decrypt_flow_request(
    envelope: EncryptedFlowRequest,
    *,
    private_key_pem: str,
    passphrase: str | None = None,
) -> DecryptedFlowEnvelope:
    """Decrypt a Meta WhatsApp Flow request using RSA-OAEP (SHA-256) + AES-GCM."""
    try:
        loaded_key = serialization.load_pem_private_key(
            private_key_pem.encode("utf-8"),
            password=passphrase.encode("utf-8") if passphrase else None,
        )
        if not isinstance(loaded_key, rsa.RSAPrivateKey):
            raise FlowDecryptionError("Configured Flows key is not an RSA private key")

        encrypted_aes_key = base64.b64decode(envelope.encrypted_aes_key)
        aes_key = loaded_key.decrypt(
            encrypted_aes_key,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None,
            ),
        )

        iv = base64.b64decode(envelope.initial_vector)
        encrypted_data = base64.b64decode(envelope.encrypted_flow_data)
        decrypted_bytes = AESGCM(aes_key).decrypt(iv, encrypted_data, associated_data=None)
        parsed = orjson.loads(decrypted_bytes)
        if not isinstance(parsed, dict):
            raise FlowDecryptionError("Decrypted flow payload is not a JSON object")

        return DecryptedFlowEnvelope(payload=parsed, aes_key=aes_key, iv=iv)
    except FlowDecryptionError:
        raise
    except Exception as exc:
        raise FlowDecryptionError(f"Failed to decrypt WhatsApp Flow request: {exc}") from exc


def encrypt_flow_response(
    response_payload: dict[str, Any],
    *,
    aes_key: bytes,
    iv: bytes,
) -> str:
    """Encrypt a Flow response with AES-GCM using the bit-inverted request IV."""
    flipped_iv = bytes(byte ^ 0xFF for byte in iv)
    plaintext = orjson.dumps(response_payload)
    encrypted = AESGCM(aes_key).encrypt(flipped_iv, plaintext, associated_data=None)
    return base64.b64encode(encrypted).decode("ascii")


def _parse_tenant_from_flow_token(flow_token: str | None) -> uuid.UUID | None:
    if not flow_token:
        return None
    parts = flow_token.split(":", 1)
    try:
        return uuid.UUID(parts[0])
    except ValueError:
        return None


def _extract_service_ids(data: dict[str, Any]) -> list[uuid.UUID]:
    raw_list = data.get("service_ids")
    if isinstance(raw_list, list):
        return [uuid.UUID(str(sid)) for sid in raw_list if sid]
    raw_single = data.get("service_id")
    if raw_single:
        return [uuid.UUID(str(raw_single))]
    return []


async def handle_flow_action(
    payload: dict[str, Any],
    *,
    session: AsyncSession,
    fallback_tenant_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Handle Meta WhatsApp Flows actions (`ping`, `INIT`, `data_exchange`)."""
    action = str(payload.get("action", "")).strip()
    version = str(payload.get("version", "3.0"))

    if action == "ping":
        return {"version": version, "data": {"status": "active"}}

    flow_token = payload.get("flow_token")
    tenant_id = (
        _parse_tenant_from_flow_token(str(flow_token) if flow_token is not None else None)
        or fallback_tenant_id
    )
    if tenant_id is None:
        return {
            "version": version,
            "screen": "BOOKING_SELECT",
            "data": {"error_message": "Estabelecimento não identificado no token."},
        }

    resolved_now = now or datetime.now(tz=UTC)
    tenant = await SqlAlchemyTenantRepository(session).get_by_id(tenant_id)
    if tenant is None:
        return {
            "version": version,
            "screen": "BOOKING_SELECT",
            "data": {"error_message": "Estabelecimento indisponível."},
        }

    tz = ZoneInfo(tenant.timezone)
    catalog_svc = CatalogService(session)
    scheduling_svc = SchedulingService(session)

    if action == "INIT":
        services = await catalog_svc.list_services(tenant_id, active_only=True)
        professionals = await catalog_svc.list_professionals(tenant_id, active_only=True)
        today = resolved_now.astimezone(tz).date()

        service_options = [
            {
                "id": str(s.id),
                "title": s.name,
                "description": (
                    f"R$ {s.price_cents / 100:.2f}".replace(".", ",")
                    + f" • {s.duration_minutes} min"
                ),
            }
            for s in services
        ]
        professional_options = [
            {"id": "any", "title": "Sem preferência"},
            *[{"id": str(p.id), "title": p.name} for p in professionals],
        ]
        date_options = [
            {
                "id": (today + timedelta(days=i)).isoformat(),
                "title": (
                    f"{_WEEKDAY_PT[(today + timedelta(days=i)).weekday()]} "
                    f"{(today + timedelta(days=i)).strftime('%d/%m')}"
                ),
            }
            for i in range(14)
        ]

        return {
            "version": version,
            "screen": "BOOKING_SELECT",
            "data": {
                "services": service_options,
                "professionals": professional_options,
                "dates": date_options,
                "slots": [],
                "has_slots": False,
            },
        }

    if action == "data_exchange":
        data = payload.get("data")
        if not isinstance(data, dict):
            data = {}

        try:
            service_ids = _extract_service_ids(data)
        except ValueError:
            return {
                "version": version,
                "screen": "BOOKING_SELECT",
                "data": {"error_message": "Serviço inválido."},
            }

        raw_prof = data.get("professional_id")
        prof_uuid = uuid.UUID(str(raw_prof)) if raw_prof and str(raw_prof) != "any" else None
        raw_slot = data.get("starts_at") or data.get("slot")
        raw_date = data.get("date")

        if raw_slot and service_ids:
            # Verify the chosen slot is still free before closing the Flow with SUCCESS
            chosen_dt = datetime.fromisoformat(str(raw_slot))
            target_day = chosen_dt.astimezone(tz).date()
            items = [
                RequestedItemInput(service_id=sid, professional_id=prof_uuid) for sid in service_ids
            ]
            available = await scheduling_svc.get_availability(
                tenant_id,
                AvailabilityQueryRequest(target_date=target_day, items=items),
                now=resolved_now,
            )
            still_free = any(s.starts_at == chosen_dt.astimezone(tz) for s in available)
            if not still_free:
                slot_options = [
                    {
                        "id": s.starts_at.isoformat(),
                        "title": (
                            f"{s.starts_at.strftime('%H:%M')} - {s.ends_at.strftime('%H:%M')}"
                        ),
                    }
                    for s in available[:20]
                ]
                return {
                    "version": version,
                    "screen": "BOOKING_SELECT",
                    "data": {
                        "slots": slot_options,
                        "has_slots": bool(slot_options),
                        "error_message": "Esse horário acabou de ser ocupado. Escolha outro.",
                    },
                }

            return {
                "version": version,
                "screen": "SUCCESS",
                "data": {
                    "extension_message_response": {
                        "params": {
                            "flow_token": str(flow_token or ""),
                            "service_ids": [str(sid) for sid in service_ids],
                            "professional_id": str(prof_uuid) if prof_uuid else "any",
                            "starts_at": chosen_dt.isoformat(),
                        }
                    }
                },
            }

        if raw_date and service_ids:
            target_date = date.fromisoformat(str(raw_date))
            items = [
                RequestedItemInput(service_id=sid, professional_id=prof_uuid) for sid in service_ids
            ]
            slots = await scheduling_svc.get_availability(
                tenant_id,
                AvailabilityQueryRequest(target_date=target_date, items=items),
                now=resolved_now,
            )
            slot_options = [
                {
                    "id": s.starts_at.isoformat(),
                    "title": f"{s.starts_at.strftime('%H:%M')} - {s.ends_at.strftime('%H:%M')}",
                }
                for s in slots[:20]
            ]
            return {
                "version": version,
                "screen": "BOOKING_SELECT",
                "data": {
                    "slots": slot_options,
                    "has_slots": bool(slot_options),
                },
            }

        return {
            "version": version,
            "screen": "BOOKING_SELECT",
            "data": {"slots": [], "has_slots": False},
        }

    return {"version": version, "data": {"status": "ignored"}}
