import uuid

import pytest
from cryptography.fernet import Fernet

from app.config import Settings
from app.shared.models import BusinessRuleError, UnauthorizedError
from app.shared.security import (
    create_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    verify_password,
)


def test_argon2_password_hash_and_verify() -> None:
    hashed = hash_password("super-secret-password")
    assert hashed != "super-secret-password"
    assert hashed.startswith("$argon2")
    assert verify_password("super-secret-password", hashed) is True
    assert verify_password("wrong-password", hashed) is False
    assert verify_password("anything", "corrupted-hash") is False


def test_jwt_roundtrip_and_invalid_token() -> None:
    settings = Settings(_env_file=None, app_env="testing")  # type: ignore[call-arg]
    user_id = uuid.uuid4()
    tenant_id = uuid.uuid4()

    token = create_access_token(
        user_id=user_id,
        tenant_id=tenant_id,
        role="owner",
        settings=settings,
    )
    claims = decode_access_token_helper(token, settings)
    assert claims.user_id == user_id
    assert claims.tenant_id == tenant_id
    assert claims.role == "owner"

    with pytest.raises(UnauthorizedError):
        decode_access_token_helper(f"{token}tampered", settings)


def decode_access_token_helper(token: str, settings: Settings):
    from app.shared.security import decode_access_token

    return decode_access_token(token, settings)


def test_fernet_channel_secret_encryption() -> None:
    key = Fernet.generate_key().decode("utf-8")
    encrypted = encrypt_secret("EAAG-meta-access-token", key)
    assert encrypted != "EAAG-meta-access-token"
    assert decrypt_secret(encrypted, key) == "EAAG-meta-access-token"

    other_key = Fernet.generate_key().decode("utf-8")
    with pytest.raises(BusinessRuleError):
        decrypt_secret(encrypted, other_key)
