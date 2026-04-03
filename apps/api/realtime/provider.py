from __future__ import annotations

from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session

from apps.api.db.models import StreamSession
from apps.api.realtime.direct_media import SourceDirectPrimaryHlsProvider
from apps.api.realtime.media import RecordingSegmentHlsProvider, RealtimeHlsSessionState
from apps.api.settings import get_settings

_DIRECT_PRIMARY_SOURCE_TYPES = frozenset({"file", "simulated_edge"})


class RealtimeMediaProvider(Protocol):
    def materialize(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
    ) -> RealtimeHlsSessionState: ...

    def resolve_asset_path(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        asset_name: str,
    ) -> Path: ...


class MixedRealtimeMediaProvider:
    def __init__(
        self,
        *,
        recording_provider: RealtimeMediaProvider | None = None,
        direct_primary_provider: RealtimeMediaProvider | None = None,
    ) -> None:
        settings = get_settings()
        self._recording_provider = recording_provider or RecordingSegmentHlsProvider()
        self._direct_primary_provider = direct_primary_provider or SourceDirectPrimaryHlsProvider()
        self._primary_direct_enabled = settings.realtime_primary_direct_enabled

    def materialize(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
    ) -> RealtimeHlsSessionState:
        _selected_provider, media_state = self._materialize_with_provider(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )
        return media_state

    def resolve_asset_path(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        asset_name: str,
    ) -> Path:
        _selected_provider, media_state = self._materialize_with_provider(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )
        return self._resolve_asset_path_from_state(
            media_state,
            camera_id=camera_id,
            profile=profile,
            asset_name=asset_name,
        )

    def _materialize_with_provider(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
    ) -> tuple[RealtimeMediaProvider, RealtimeHlsSessionState]:
        if not self._should_use_direct_primary(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            profile=profile,
        ):
            return self._materialize_recording(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
            )

        direct_state = self._direct_primary_provider.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )
        direct_profile_state = direct_state.profiles.get(profile)
        if direct_profile_state is not None and direct_profile_state.status == "ready":
            return self._direct_primary_provider, direct_state

        return self._materialize_recording(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )

    def _materialize_recording(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
    ) -> tuple[RealtimeMediaProvider, RealtimeHlsSessionState]:
        recording_state = self._recording_provider.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )
        return self._recording_provider, recording_state

    def _should_use_direct_primary(
        self,
        db: Session,
        *,
        camera_id: int,
        stream_session_id: int | None,
        profile: str,
    ) -> bool:
        if profile != "primary":
            return False
        if stream_session_id is None:
            return False
        if not self._primary_direct_enabled:
            return False

        stream_session = db.get(StreamSession, stream_session_id)
        if stream_session is None or stream_session.camera_id != camera_id:
            return False

        normalized_source = stream_session.normalized_source
        if not isinstance(normalized_source, dict):
            return False

        source_type = str(normalized_source.get("source_type", "")).strip()
        return source_type in _DIRECT_PRIMARY_SOURCE_TYPES

    def _resolve_asset_path_from_state(
        self,
        media_state: RealtimeHlsSessionState,
        *,
        camera_id: int,
        profile: str,
        asset_name: str,
    ) -> Path:
        profile_state = media_state.profiles.get(profile)
        if profile_state is None:
            raise ValueError(f"Realtime media is not ready for camera {camera_id} profile {profile}")
        if profile_state.status == "degraded":
            raise RuntimeError(profile_state.error or f"Realtime media is degraded for camera {camera_id} profile {profile}")
        if profile_state.status != "ready":
            raise ValueError(f"Realtime media is not ready for camera {camera_id} profile {profile}")

        if asset_name == "index.m3u8":
            candidate = profile_state.playlist_path
        else:
            if asset_name not in profile_state.asset_names:
                raise ValueError(f"Realtime media asset {asset_name} does not exist")
            candidate = profile_state.playlist_path.parent / asset_name

        try:
            exists = candidate.exists() and candidate.is_file()
        except OSError as error:
            raise RuntimeError(str(error)) from error
        if not exists:
            raise ValueError(f"Realtime media asset {asset_name} does not exist")
        return candidate


def get_realtime_media_provider() -> RealtimeMediaProvider:
    return MixedRealtimeMediaProvider()


__all__ = [
    "MixedRealtimeMediaProvider",
    "RealtimeMediaProvider",
    "get_realtime_media_provider",
]
