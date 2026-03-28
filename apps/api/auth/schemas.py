from pydantic import BaseModel, EmailStr


class LoginRequest(BaseModel):
    """Credentials used to start an authenticated session."""

    email: EmailStr
    password: str


class SessionUser(BaseModel):
    """User details returned to authenticated clients."""

    id: int
    email: EmailStr
    display_name: str
    roles: list[str]


class SessionContext(BaseModel):
    """Identity and access control state for the current user."""

    user: SessionUser
    permissions: list[str]
    sections: list[str]


class SessionPayload(SessionContext):
    """Session metadata returned when a client logs in."""

    access_token: str
    token_type: str
    expires_in: int
