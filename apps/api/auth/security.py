from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from apps.api.settings import get_settings

password_hash = PasswordHash.recommended()
DUMMY_PASSWORD_VALUE = "citymot-auth-dummy-password"


class AuthConfigurationError(RuntimeError):
    """Raised when runtime auth configuration is missing."""


def _auth_secret_key() -> str:
    settings = get_settings()
    secret = settings.auth_secret_key
    if secret is None:
        raise AuthConfigurationError("CITYMOT_AUTH_SECRET_KEY is not configured")
    secret_value = secret.get_secret_value()
    if not secret_value.strip():
        raise AuthConfigurationError("CITYMOT_AUTH_SECRET_KEY is blank")
    return secret_value


def hash_password(password: str) -> str:
    """Hash a plain-text password using the configured password hasher."""

    return password_hash.hash(password)


def verify_password(password: str, password_hash_value: str) -> bool:
    """Verify a plain-text password against a stored password hash."""

    try:
        return password_hash.verify(password, password_hash_value)
    except UnknownHashError:
        return False


@lru_cache(maxsize=1)
def get_dummy_password_hash() -> str:
    """Return a cached dummy password hash aligned with the active hasher."""

    return password_hash.hash(DUMMY_PASSWORD_VALUE)


def create_access_token(subject: str) -> tuple[str, int]:
    """Create a signed access token for the provided subject."""

    settings = get_settings()
    expires_in = settings.auth_access_token_ttl_minutes * 60
    expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)
    token = jwt.encode(
        {"sub": subject, "exp": expires_at, "type": "access"},
        _auth_secret_key(),
        algorithm=settings.auth_algorithm,
    )
    return token, expires_in


def decode_access_token(token: str) -> dict[str, object]:
    """Decode and validate a signed access token."""

    settings = get_settings()
    payload = jwt.decode(
        token,
        _auth_secret_key(),
        algorithms=[settings.auth_algorithm],
        options={"require": ["exp", "sub", "type"]},
    )
    if payload.get("type") != "access" or not payload.get("sub"):
        raise jwt.InvalidTokenError("Invalid access token payload")
    return payload
