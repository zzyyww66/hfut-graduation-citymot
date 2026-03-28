import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_current_user, get_db
from apps.api.auth.schemas import LoginRequest, SessionContext, SessionPayload, SessionUser
from apps.api.auth.security import AuthConfigurationError, create_access_token, verify_password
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


def _build_session_payload(user: User) -> SessionPayload:
    session_context = _build_session_context(user)
    try:
        access_token, expires_in = create_access_token(user.email)
    except (AuthConfigurationError, jwt.PyJWTError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured",
        ) from exc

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
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    return _build_session_payload(user)


@router.get("/me", response_model=SessionContext)
def me(user: User = Depends(get_current_user)) -> SessionContext:
    return _build_session_context(user)
