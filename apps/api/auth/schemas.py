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


class SessionPayload(BaseModel):
    """Session metadata and access control state for the current user."""

    access_token: str
    token_type: str
    expires_in: int
    user: SessionUser
    permissions: list[str]
    sections: list[str]
