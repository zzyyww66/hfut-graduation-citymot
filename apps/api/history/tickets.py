from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import math
from uuid import uuid4

import jwt

from apps.api.history import HISTORY_MEDIA_PROFILES
from apps.api.settings import get_settings

HISTORY_MEDIA_TICKET_AUDIENCE = "history-media"


@dataclass(frozen=True)
class HistoryMediaTicketPayload:
    audience: str
    user_id: int
    camera_id: int
    profile: str
    window_start: datetime
    window_end: datetime
    nonce: str | None = None


def _secret() -> str:
    secret = get_settings().auth_secret_key
    if secret is None or not secret.get_secret_value().strip():
        raise RuntimeError("CITYMOT_AUTH_SECRET_KEY must be configured for history tickets")
    return secret.get_secret_value()


def _algorithm() -> str:
    return get_settings().auth_algorithm


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _coerce_int_claim(value: object, *, claim_name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise jwt.InvalidTokenError(f"History media ticket has invalid {claim_name}") from exc


def _coerce_datetime_claim(value: object, *, claim_name: str) -> datetime:
    if not isinstance(value, str):
        raise jwt.InvalidTokenError(f"History media ticket is missing {claim_name}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise jwt.InvalidTokenError(f"History media ticket has invalid {claim_name}") from exc
    return _normalize_utc(parsed)


def history_media_ticket_expires_at(
    *,
    window_start: datetime,
    window_end: datetime,
    issued_at: datetime | None = None,
) -> datetime:
    settings = get_settings()
    resolved_issued_at = datetime.now(UTC) if issued_at is None else _normalize_utc(issued_at)
    window_duration_seconds = max(
        math.ceil((_normalize_utc(window_end) - _normalize_utc(window_start)).total_seconds()),
        0,
    )
    ttl_seconds = max(settings.history_max_window_seconds, window_duration_seconds)
    ttl_seconds += max(int(settings.realtime_hls_segment_seconds), 2)
    return resolved_issued_at + timedelta(seconds=ttl_seconds)


def issue_history_media_ticket(
    *,
    user_id: int,
    camera_id: int,
    profile: str,
    window_start: datetime,
    window_end: datetime,
    issued_at: datetime | None = None,
) -> str:
    if profile not in HISTORY_MEDIA_PROFILES:
        raise ValueError(f"Unsupported history media profile: {profile}")

    now = datetime.now(UTC) if issued_at is None else _normalize_utc(issued_at)
    expires_at = history_media_ticket_expires_at(
        window_start=window_start,
        window_end=window_end,
        issued_at=now,
    )
    payload = {
        "sub": str(user_id),
        "aud": HISTORY_MEDIA_TICKET_AUDIENCE,
        "camera_id": camera_id,
        "profile": profile,
        "window_start": _normalize_utc(window_start).isoformat(),
        "window_end": _normalize_utc(window_end).isoformat(),
        "jti": uuid4().hex,
        "iat": now,
        "exp": expires_at,
    }
    return jwt.encode(payload, _secret(), algorithm=_algorithm())


def decode_history_media_ticket(token: str) -> HistoryMediaTicketPayload:
    payload = jwt.decode(
        token,
        _secret(),
        algorithms=[_algorithm()],
        audience=HISTORY_MEDIA_TICKET_AUDIENCE,
        options={"require": ["aud", "exp", "iat", "sub"]},
    )
    profile = str(payload.get("profile") or "")
    if profile not in HISTORY_MEDIA_PROFILES:
        raise jwt.InvalidTokenError("History media ticket has invalid profile")

    camera_id = payload.get("camera_id")
    if camera_id is None:
        raise jwt.InvalidTokenError("History media ticket is missing camera_id")

    return HistoryMediaTicketPayload(
        audience=str(payload["aud"]),
        user_id=_coerce_int_claim(payload.get("sub"), claim_name="sub"),
        camera_id=_coerce_int_claim(camera_id, claim_name="camera_id"),
        profile=profile,
        window_start=_coerce_datetime_claim(payload.get("window_start"), claim_name="window_start"),
        window_end=_coerce_datetime_claim(payload.get("window_end"), claim_name="window_end"),
        nonce=None if payload.get("jti") is None else str(payload["jti"]),
    )


__all__ = [
    "HISTORY_MEDIA_TICKET_AUDIENCE",
    "HistoryMediaTicketPayload",
    "decode_history_media_ticket",
    "history_media_ticket_expires_at",
    "issue_history_media_ticket",
]
