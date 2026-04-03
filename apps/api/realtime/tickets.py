from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from apps.api.realtime import HLS_MEDIA_PROFILES, REALTIME_MEDIA_PROVIDER_KINDS
from apps.api.settings import get_settings

WS_TICKET_AUDIENCE = "realtime-ws"
MEDIA_TICKET_AUDIENCE = "realtime-media"


@dataclass(frozen=True)
class TicketPayload:
    audience: str
    user_id: int
    camera_id: int | None = None
    profile: str | None = None
    stream_session_id: int | None = None
    provider_kind: str | None = None


def _secret() -> str:
    secret = get_settings().auth_secret_key
    if secret is None or not secret.get_secret_value().strip():
        raise RuntimeError("CITYMOT_AUTH_SECRET_KEY must be configured for realtime tickets")
    return secret.get_secret_value()


def _algorithm() -> str:
    return get_settings().auth_algorithm


def _coerce_int_claim(value: object, *, claim_name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise jwt.InvalidTokenError(f"Realtime ticket has invalid {claim_name}") from exc


def _decode_ticket(token: str, *, audience: str) -> TicketPayload:
    payload = jwt.decode(
        token,
        _secret(),
        algorithms=[_algorithm()],
        audience=audience,
        options={"require": ["aud", "exp", "iat", "sub"]},
    )
    subject = payload.get("sub")
    if subject is None:
        raise jwt.InvalidTokenError("Realtime ticket is missing subject")

    camera_id = payload.get("camera_id")
    stream_session_id = payload.get("stream_session_id")
    provider_kind = payload.get("provider_kind")
    return TicketPayload(
        audience=str(payload["aud"]),
        user_id=_coerce_int_claim(subject, claim_name="sub"),
        camera_id=None if camera_id is None else _coerce_int_claim(camera_id, claim_name="camera_id"),
        profile=None if payload.get("profile") is None else str(payload["profile"]),
        stream_session_id=None
        if stream_session_id is None
        else _coerce_int_claim(stream_session_id, claim_name="stream_session_id"),
        provider_kind=None if provider_kind is None else str(provider_kind),
    )


def issue_ws_ticket(*, user_id: int) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "aud": WS_TICKET_AUDIENCE,
        "iat": now,
        "exp": now + timedelta(seconds=settings.realtime_ws_ticket_ttl_seconds),
    }
    return jwt.encode(payload, _secret(), algorithm=_algorithm())


def decode_ws_ticket(token: str) -> TicketPayload:
    return _decode_ticket(token, audience=WS_TICKET_AUDIENCE)


def issue_media_ticket(
    *,
    user_id: int,
    camera_id: int,
    profile: str,
    stream_session_id: int | None,
    provider_kind: str | None = None,
) -> str:
    if profile not in HLS_MEDIA_PROFILES:
        raise ValueError(f"Unsupported realtime media profile: {profile}")
    if provider_kind is not None and provider_kind not in REALTIME_MEDIA_PROVIDER_KINDS:
        raise ValueError(f"Unsupported realtime media provider kind: {provider_kind}")

    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "aud": MEDIA_TICKET_AUDIENCE,
        "camera_id": camera_id,
        "profile": profile,
        "stream_session_id": stream_session_id,
        "iat": now,
        "exp": now + timedelta(seconds=settings.realtime_media_ticket_ttl_seconds),
    }
    if provider_kind is not None:
        payload["provider_kind"] = provider_kind
    return jwt.encode(payload, _secret(), algorithm=_algorithm())


def decode_media_ticket(token: str) -> TicketPayload:
    payload = _decode_ticket(token, audience=MEDIA_TICKET_AUDIENCE)
    if payload.camera_id is None:
        raise jwt.InvalidTokenError("Realtime media ticket is missing camera_id")
    if payload.profile not in HLS_MEDIA_PROFILES:
        raise jwt.InvalidTokenError("Realtime media ticket has invalid profile")
    if payload.provider_kind is not None and payload.provider_kind not in REALTIME_MEDIA_PROVIDER_KINDS:
        raise jwt.InvalidTokenError("Realtime media ticket has invalid provider_kind")
    return payload


__all__ = [
    "MEDIA_TICKET_AUDIENCE",
    "TicketPayload",
    "WS_TICKET_AUDIENCE",
    "decode_media_ticket",
    "decode_ws_ticket",
    "issue_media_ticket",
    "issue_ws_ticket",
]
