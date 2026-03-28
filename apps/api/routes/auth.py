import jwt
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import AuthenticatedSession, get_current_auth_session, get_db
from apps.api.auth.schemas import LoginRequest, SessionContext, SessionPayload, SessionUser
from apps.api.auth.security import (
    AuthConfigurationError,
    create_access_token,
    get_dummy_password_hash,
    verify_password,
)
from apps.api.auth.service import allowed_sections, collect_permissions, get_user_by_email
from apps.api.db.models.auth import User

router = APIRouter(prefix="/auth", tags=["auth"])


def _build_session_context(user: User) -> SessionContext:
    permissions = collect_permissions(user)
    return SessionContext(
        user=SessionUser(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            roles=sorted(role.slug for role in user.roles),
        ),
        permissions=permissions,
        sections=allowed_sections(permissions),
    )


def _build_session_payload(user: User, *, access_token: str, expires_in: int) -> SessionPayload:
    session_context = _build_session_context(user)

    return SessionPayload(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
        user=session_context.user,
        permissions=session_context.permissions,
        sections=session_context.sections,
    )


@router.post("/login", response_model=SessionPayload)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> SessionPayload:
    user = get_user_by_email(db, str(payload.email))
    password_matches = verify_password(
        payload.password,
        user.password_hash if user is not None else get_dummy_password_hash(),
    )
    if user is None or not user.is_active or not password_matches:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    try:
        access_token, expires_in = create_access_token(str(user.id))
    except (AuthConfigurationError, jwt.PyJWTError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured",
        ) from exc

    return _build_session_payload(user, access_token=access_token, expires_in=expires_in)


@router.get("/me", response_model=SessionPayload)
def me(session: AuthenticatedSession = Depends(get_current_auth_session)) -> SessionPayload:
    return _build_session_payload(
        session.user,
        access_token=session.access_token,
        expires_in=session.expires_in,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(_: AuthenticatedSession = Depends(get_current_auth_session)) -> Response:
    return Response(status_code=status.HTTP_204_NO_CONTENT)
