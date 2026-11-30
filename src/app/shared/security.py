import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from cryptography.fernet import Fernet, InvalidToken
from pwdlib import PasswordHash

from app.config import Settings
from app.shared.models import BusinessRuleError, UnauthorizedError
from app.shared.schemas import ChannelCredentials, ChannelKind

_password_hash = PasswordHash.recommended()

TokenType = Literal["access", "refresh"]


@dataclass(frozen=True, slots=True)
class TokenClaims:
    """Validated claims extracted from a JWT access or refresh token."""

    user_id: uuid.UUID
    tenant_id: uuid.UUID | None
    role: str
    token_type: TokenType
    jti: str
    expires_at: datetime


def hash_password(password: str) -> str:
    """Hash a plaintext password with Argon2."""
    return _password_hash.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a stored Argon2 hash."""
    try:
        return _password_hash.verify(plain_password, hashed_password)
    except Exception:
        return False


def create_access_token(
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID | None,
    role: str,
    settings: Settings,
) -> str:
    """Create a short-lived signed JWT access token."""
    now = datetime.now(tz=UTC)
    expires_at = now + timedelta(minutes=settings.jwt_expire_minutes)
    payload: dict[str, str | int | None] = {
        "sub": str(user_id),
        "tid": str(tenant_id) if tenant_id is not None else None,
        "role": role,
        "typ": "access",
        "jti": uuid.uuid7().hex,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(
        payload,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )


def create_refresh_token(
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID | None,
    role: str,
    settings: Settings,
) -> tuple[str, str, int]:
    """Create a long-lived signed JWT refresh token returning `(token, jti, ttl_seconds)`."""
    now = datetime.now(tz=UTC)
    ttl_seconds = settings.jwt_refresh_expire_days * 86400
    expires_at = now + timedelta(seconds=ttl_seconds)
    jti = uuid.uuid7().hex
    payload: dict[str, str | int | None] = {
        "sub": str(user_id),
        "tid": str(tenant_id) if tenant_id is not None else None,
        "role": role,
        "typ": "refresh",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(
        payload,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    return token, jti, ttl_seconds


def decode_token(
    token: str,
    settings: Settings,
    *,
    expected_type: TokenType = "access",
) -> TokenClaims:
    """Decode and validate a JWT access or refresh token."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
        )
        raw_type = str(payload.get("typ", "access"))
        if raw_type != expected_type:
            raise UnauthorizedError("Unexpected token type")

        raw_tid = payload.get("tid")
        tenant_id = uuid.UUID(str(raw_tid)) if raw_tid else None

        return TokenClaims(
            user_id=uuid.UUID(str(payload["sub"])),
            tenant_id=tenant_id,
            role=str(payload["role"]),
            token_type=expected_type,
            jti=str(payload.get("jti", "")),
            expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
        )
    except UnauthorizedError:
        raise
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise UnauthorizedError("Invalid or expired authentication token") from exc


def decode_access_token(token: str, settings: Settings) -> TokenClaims:
    """Decode and validate a JWT access token."""
    return decode_token(token, settings, expected_type="access")


def encrypt_secret(plaintext: str, key: str) -> str:
    """Encrypt a sensitive channel credential using a Fernet key."""
    try:
        fernet = Fernet(key.encode("utf-8"))
        return fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")
    except Exception as exc:
        raise BusinessRuleError("Invalid CHANNEL_ENCRYPTION_KEY configuration") from exc


def decrypt_secret(ciphertext: str, key: str) -> str:
    """Decrypt a sensitive channel credential using a Fernet key."""
    try:
        fernet = Fernet(key.encode("utf-8"))
        return fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise BusinessRuleError("Unable to decrypt stored channel secret") from exc


def resolve_channel_credentials(
    *,
    channel_type: ChannelKind,
    external_account_id: str,
    access_token_encrypted: str | None,
    whatsapp_flow_id: str | None,
    settings: Settings,
) -> ChannelCredentials:
    """Resolve outbound channel credentials (per-tenant encrypted or global fallback)."""
    if access_token_encrypted and settings.channel_encryption_key is not None:
        token = decrypt_secret(
            access_token_encrypted,
            settings.channel_encryption_key.get_secret_value(),
        )
    elif channel_type == "whatsapp":
        token = settings.whatsapp_access_token.get_secret_value()
    else:
        token = ""

    return ChannelCredentials(
        channel_type=channel_type,
        external_account_id=external_account_id,
        access_token=token,
        whatsapp_flow_id=whatsapp_flow_id,
    )
