from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session

from apps.api.db.models import StreamSession
from apps.api.realtime.direct_media import SourceDirectPrimaryHlsProvider
from apps.api.realtime.media import LiveRecordingSegmentHlsProvider, RealtimeHlsSessionState
from apps.api.settings import get_settings

_DIRECT_PRIMARY_SOURCE_TYPES = frozenset({"file", "simulated_edge"})
_DIRECT_PRIMARY_PROVIDER_KIND = "direct_primary"
_RECORDING_PROVIDER_KIND = "recording"


class LiveSessionMediaProviderError(RuntimeError):
    """Raised when live session media cannot be materialized for analysis."""


@dataclass(frozen=True, slots=True)
class LiveSessionMediaWindow:
    camera_id: int
    camera_slug: str
    stream_session_id: int
    playlist_path: Path
    media_start_at: datetime
    latest_segment_end: datetime | None


class LiveSessionMediaProvider(Protocol):
    def materialize_session_window(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int,
    ) -> LiveSessionMediaWindow: ...


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _playlist_duration_seconds(playlist_path: Path) -> float:
    duration_seconds = 0.0
    for raw_line in playlist_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line.startswith("#EXTINF:"):
            continue
        token = line.split(":", 1)[1].split(",", 1)[0].strip()
        try:
            duration_seconds += float(token)
        except ValueError as error:
            raise LiveSessionMediaProviderError(
                f"Live session playlist contains an invalid EXTINF duration: {token}"
            ) from error
    if duration_seconds <= 0:
        raise LiveSessionMediaProviderError("Live session playlist contains no playable media duration")
    return duration_seconds


def _source_type_for_session(stream_session: StreamSession) -> str | None:
    normalized_source = stream_session.normalized_source
    if not isinstance(normalized_source, dict):
        return None
    source_type = normalized_source.get("source_type")
    if not isinstance(source_type, str):
        return None
    normalized_source_type = source_type.strip()
    return normalized_source_type or None


def _primary_profile_ready(media_state: RealtimeHlsSessionState) -> bool:
    profile_state = media_state.profiles.get("primary")
    return profile_state is not None and profile_state.status == "ready"


class SessionScopedLiveSessionMediaProvider:
    def __init__(
        self,
        *,
        direct_primary_provider: SourceDirectPrimaryHlsProvider | None = None,
        recording_provider: LiveRecordingSegmentHlsProvider | None = None,
        hls_root: Path | None = None,
    ) -> None:
        settings = get_settings()
        live_hls_root = (hls_root or settings.realtime_hls_root / "_live_session").resolve()
        self._direct_primary_provider = direct_primary_provider or SourceDirectPrimaryHlsProvider(
            hls_root=live_hls_root
        )
        self._recording_provider = recording_provider or LiveRecordingSegmentHlsProvider(
            hls_root=live_hls_root
        )

    def materialize_session_window(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int,
    ) -> LiveSessionMediaWindow:
        stream_session = db.get(StreamSession, stream_session_id)
        if stream_session is None or stream_session.camera_id != camera_id:
            raise LiveSessionMediaProviderError(
                f"Stream session {stream_session_id} does not exist for camera {camera_id}"
            )

        media_state = self._materialize_live_media_state(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_session=stream_session,
        )
        profile_state = media_state.profiles.get("primary")
        if profile_state is None:
            raise LiveSessionMediaProviderError(
                f"Live session media did not materialize a primary profile for camera {camera_id}"
            )
        if profile_state.status == "degraded":
            raise LiveSessionMediaProviderError(
                profile_state.error or f"Live session media degraded for camera {camera_id}"
            )
        if profile_state.status != "ready":
            raise LiveSessionMediaProviderError(
                profile_state.error or f"Live session media is not ready for camera {camera_id}"
            )

        playlist_path = profile_state.playlist_path
        if not playlist_path.exists() or not playlist_path.is_file():
            raise LiveSessionMediaProviderError(
                f"Live session playlist does not exist for camera {camera_id}: {playlist_path}"
            )

        playlist_duration_seconds = _playlist_duration_seconds(playlist_path)
        latest_segment_end = (
            None if media_state.latest_segment_end is None else _normalize_utc(media_state.latest_segment_end)
        )
        media_start_at = _normalize_utc(stream_session.started_at)
        if latest_segment_end is not None:
            media_start_at = max(
                media_start_at,
                latest_segment_end - timedelta(seconds=playlist_duration_seconds),
            )

        return LiveSessionMediaWindow(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            playlist_path=playlist_path,
            media_start_at=media_start_at,
            latest_segment_end=latest_segment_end,
        )

    def _materialize_live_media_state(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int,
        stream_session: StreamSession,
    ) -> RealtimeHlsSessionState:
        source_type = _source_type_for_session(stream_session)
        if source_type in _DIRECT_PRIMARY_SOURCE_TYPES:
            direct_state = self._direct_primary_provider.materialize(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile="primary",
                provider_kind=_DIRECT_PRIMARY_PROVIDER_KIND,
            )
            if _primary_profile_ready(direct_state):
                return direct_state

            recording_state = self._recording_provider.materialize(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile="primary",
                provider_kind=_RECORDING_PROVIDER_KIND,
            )
            if _primary_profile_ready(recording_state):
                return recording_state
            return direct_state

        return self._recording_provider.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
            provider_kind=_RECORDING_PROVIDER_KIND,
        )


RecorderBackedLiveSessionMediaProvider = SessionScopedLiveSessionMediaProvider


_LIVE_SESSION_MEDIA_PROVIDER = SessionScopedLiveSessionMediaProvider()


def get_live_session_media_provider() -> LiveSessionMediaProvider:
    return _LIVE_SESSION_MEDIA_PROVIDER


__all__ = [
    "LiveSessionMediaProvider",
    "LiveSessionMediaProviderError",
    "LiveSessionMediaWindow",
    "SessionScopedLiveSessionMediaProvider",
    "RecorderBackedLiveSessionMediaProvider",
    "get_live_session_media_provider",
]
