from collections.abc import Generator
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from apps.api.auth.security import AuthConfigurationError, decode_access_token
from apps.api.auth.service import collect_permissions, get_user_by_email
from apps.api.db.models.auth import User
from apps.api.db.session import SessionLocal

bearer = HTTPBearer(auto_error=False)
BEARER_CHALLENGE = "Bearer"


def _unauthorized(detail: str = "Invalid credentials") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": BEARER_CHALLENGE},
    )


def get_db() -> Generator[Session, None, None]:
    """Yield a database session for the lifetime of the request."""

    with SessionLocal() as session:
        yield session


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    """Resolve the active user from a bearer token."""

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

    user = get_user_by_email(db, str(payload["sub"]))
    if user is None or not user.is_active:
        raise _unauthorized()
    return user


def require_permission(permission_slug: str):
    """Return a dependency that enforces a single permission slug."""

    def dependency(user: User = Depends(get_current_user)) -> Any:
        permissions = set(collect_permissions(user))
        if permission_slug not in permissions:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        return user

    return dependency
