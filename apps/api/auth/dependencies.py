from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime
from secrets import compare_digest
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from apps.api.auth.security import AuthConfigurationError, decode_access_token
from apps.api.auth.service import collect_permissions, get_user_by_id
from apps.api.db.models.auth import User
from apps.api.db.session import SessionLocal
from apps.api.settings import get_settings

bearer = HTTPBearer(auto_error=False)
edge_ingest_bearer = HTTPBearer(auto_error=False)
BEARER_CHALLENGE = "Bearer"


@dataclass(frozen=True)
class AuthenticatedSession:
    """Authenticated request context derived from the presented bearer token."""

    user: User
    access_token: str
    expires_in: int


def _unauthorized(detail: str = "Invalid credentials") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": BEARER_CHALLENGE},
    )


def _current_timestamp() -> int:
    return int(datetime.now(UTC).timestamp())


def _expires_in_from_payload(payload: dict[str, object]) -> int:
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)):
        raise _unauthorized()
    return max(int(exp) - _current_timestamp(), 0)


def _user_id_from_payload(payload: dict[str, object]) -> int:
    subject = payload.get("sub")
    try:
        user_id = int(str(subject))
    except (TypeError, ValueError) as exc:
        raise _unauthorized() from exc
    if user_id <= 0:
        raise _unauthorized()
    return user_id


def get_db() -> Generator[Session, None, None]:
    """Yield a database session for the lifetime of the request."""

    with SessionLocal() as session:
        yield session


def get_current_auth_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> AuthenticatedSession:
    """Resolve the active authenticated session from a bearer token."""

    if credentials is None:
        raise _unauthorized("Not authenticated")

    try:
        payload = decode_access_token(credentials.credentials)
    except AuthConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured",
        ) from exc
    except jwt.PyJWTError as exc:
        raise _unauthorized() from exc

    user = get_user_by_id(db, _user_id_from_payload(payload))
    if user is None or not user.is_active:
        raise _unauthorized()

    return AuthenticatedSession(
        user=user,
        access_token=credentials.credentials,
        expires_in=_expires_in_from_payload(payload),
    )


def get_current_user(session: AuthenticatedSession = Depends(get_current_auth_session)) -> User:
    """Resolve the active user from a bearer token."""

    return session.user


def require_edge_ingest_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(edge_ingest_bearer),
) -> str:
    """Validate the dedicated edge-ingest bearer token."""

    configured_token = get_settings().edge_ingest_token.get_secret_value().strip()
    if not configured_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Edge ingest authentication is not configured",
        )

    if credentials is None:
        raise _unauthorized("Not authenticated")

    if not compare_digest(credentials.credentials, configured_token):
        raise _unauthorized("Invalid edge ingest token")

    return credentials.credentials


def require_permission(permission_slug: str):
    """Return a dependency that enforces a single permission slug."""

    def dependency(user: User = Depends(get_current_user)) -> Any:
        permissions = set(collect_permissions(user))
        if permission_slug not in permissions:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        return user

    return dependency
