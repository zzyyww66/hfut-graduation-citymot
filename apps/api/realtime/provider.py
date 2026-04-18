from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session

from apps.api.db.models import StreamSession
from apps.api.realtime.direct_media import SourceDirectPrimaryHlsProvider
from apps.api.realtime.media import RecordingSegmentHlsProvider, RealtimeHlsSessionState
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)

RECORDING_PROVIDER_KIND = "recording"
DIRECT_PRIMARY_PROVIDER_KIND = "direct_primary"
_DIRECT_PRIMARY_PREFERRED_SOURCE_TYPES = frozenset({"file"})
_SIMULATED_EDGE_SOURCE_TYPE = "simulated_edge"


class RealtimeMediaProvider(Protocol):
    def describe(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        provider_kind: str | None = None,
    ) -> RealtimeHlsSessionState: ...

    def materialize(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        provider_kind: str | None = None,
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
        provider_kind: str | None = None,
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
        provider_kind: str | None = None,
    ) -> RealtimeHlsSessionState:
        _selected_provider, media_state = self._materialize_with_provider(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
            provider_kind=provider_kind,
        )
        return media_state

    def describe(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        provider_kind: str | None = None,
    ) -> RealtimeHlsSessionState:
        _selected_provider, media_state = self._describe_with_provider(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
            provider_kind=provider_kind,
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
        provider_kind: str | None = None,
    ) -> Path:
        if provider_kind is not None:
            return self._provider_for_kind(provider_kind).resolve_asset_path(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                asset_name=asset_name,
                provider_kind=provider_kind,
            )

        media_state = self.materialize(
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
        provider_kind: str | None = None,
    ) -> tuple[RealtimeMediaProvider, RealtimeHlsSessionState]:
        if provider_kind is not None:
            provider = self._provider_for_kind(provider_kind)
            return provider, provider.materialize(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                provider_kind=provider_kind,
            )

        source_type = self._source_type_for_session(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
        )
        if source_type == _SIMULATED_EDGE_SOURCE_TYPE:
            recording_provider, recording_state = self._materialize_recording(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
            )
            recording_profile_state = recording_state.profiles.get(profile)
            if recording_profile_state is not None and recording_profile_state.status == "ready":
                return recording_provider, recording_state

            # Only the primary profile ever falls back to direct_primary; the
            # tile mosaic always comes from the recording segments so tiles stay
            # aligned with their overlay frames. Without this guard, non-ready
            # tile requests for simulated_edge sources would leak into the
            # direct_primary pipeline whose dimensions differ from the tile
            # profile expectations.
            if profile == "primary" and self._primary_direct_enabled:
                LOGGER.debug(
                    "Recording provider not ready for camera %s session %s profile=%s (status=%s); trying direct_primary",
                    camera_id,
                    stream_session_id,
                    profile,
                    recording_profile_state.status if recording_profile_state else "no-profile",
                )
                direct_state = self._direct_primary_provider.materialize(
                    db,
                    camera_id=camera_id,
                    camera_slug=camera_slug,
                    stream_session_id=stream_session_id,
                    profile=profile,
                    provider_kind=DIRECT_PRIMARY_PROVIDER_KIND,
                )
                direct_profile_state = direct_state.profiles.get(profile)
                if direct_profile_state is not None and direct_profile_state.status == "ready":
                    return self._direct_primary_provider, direct_state
                LOGGER.debug(
                    "Direct primary provider not ready for camera %s session %s (status=%s)",
                    camera_id,
                    stream_session_id,
                    direct_profile_state.status if direct_profile_state else "no-profile",
                )

            LOGGER.warning(
                "No provider ready for camera %s session %s profile=%s; returning recording fallback",
                camera_id,
                stream_session_id,
                profile,
            )
            return recording_provider, recording_state

        if not self._should_use_direct_primary(
            source_type=source_type,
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
            provider_kind=DIRECT_PRIMARY_PROVIDER_KIND,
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

    def _describe_with_provider(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        provider_kind: str | None = None,
    ) -> tuple[RealtimeMediaProvider, RealtimeHlsSessionState]:
        if provider_kind is not None:
            provider = self._provider_for_kind(provider_kind)
            return provider, self._describe_provider(
                provider,
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                provider_kind=provider_kind,
            )

        source_type = self._source_type_for_session(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
        )
        if source_type == _SIMULATED_EDGE_SOURCE_TYPE:
            recording_provider, recording_state = self._describe_recording(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
            )
            recording_profile_state = recording_state.profiles.get(profile)
            if recording_profile_state is not None and recording_profile_state.status == "ready":
                return recording_provider, recording_state

            # Tile profiles stay on the recording pipeline; only primary falls
            # back to direct_primary (see _materialize_with_provider).
            if profile == "primary" and self._primary_direct_enabled:
                direct_state = self._describe_provider(
                    self._direct_primary_provider,
                    db,
                    camera_id=camera_id,
                    camera_slug=camera_slug,
                    stream_session_id=stream_session_id,
                    profile=profile,
                    provider_kind=DIRECT_PRIMARY_PROVIDER_KIND,
                )
                direct_profile_state = direct_state.profiles.get(profile)
                if direct_profile_state is not None and direct_profile_state.status == "ready":
                    return self._direct_primary_provider, direct_state

            return recording_provider, recording_state

        if not self._should_use_direct_primary(
            source_type=source_type,
            profile=profile,
        ):
            return self._describe_recording(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
            )

        direct_state = self._describe_provider(
            self._direct_primary_provider,
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
            provider_kind=DIRECT_PRIMARY_PROVIDER_KIND,
        )
        direct_profile_state = direct_state.profiles.get(profile)
        if direct_profile_state is not None and direct_profile_state.status == "ready":
            return self._direct_primary_provider, direct_state

        return self._describe_recording(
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
            provider_kind=RECORDING_PROVIDER_KIND,
        )
        return self._recording_provider, recording_state

    def _describe_recording(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
    ) -> tuple[RealtimeMediaProvider, RealtimeHlsSessionState]:
        recording_state = self._describe_provider(
            self._recording_provider,
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
            provider_kind=RECORDING_PROVIDER_KIND,
        )
        return self._recording_provider, recording_state

    def _describe_provider(
        self,
        provider: RealtimeMediaProvider,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        provider_kind: str | None = None,
    ) -> RealtimeHlsSessionState:
        describe = getattr(provider, "describe", None)
        if callable(describe):
            return describe(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                provider_kind=provider_kind,
            )
        return provider.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
            provider_kind=provider_kind,
        )

    def _should_use_direct_primary(
        self,
        *,
        source_type: str | None,
        profile: str,
    ) -> bool:
        if profile != "primary":
            return False
        if not self._primary_direct_enabled:
            return False
        return source_type in _DIRECT_PRIMARY_PREFERRED_SOURCE_TYPES

    def _source_type_for_session(
        self,
        db: Session,
        *,
        camera_id: int,
        stream_session_id: int | None,
    ) -> str | None:
        if stream_session_id is None:
            return None

        stream_session = db.get(StreamSession, stream_session_id)
        if stream_session is None or stream_session.camera_id != camera_id:
            return None

        normalized_source = stream_session.normalized_source
        if not isinstance(normalized_source, dict):
            return None

        source_type = normalized_source.get("source_type")
        if not isinstance(source_type, str):
            return None
        normalized_source_type = source_type.strip()
        return normalized_source_type or None

    def _provider_for_kind(self, provider_kind: str) -> RealtimeMediaProvider:
        if provider_kind == RECORDING_PROVIDER_KIND:
            return self._recording_provider
        if provider_kind == DIRECT_PRIMARY_PROVIDER_KIND:
            return self._direct_primary_provider
        raise ValueError(f"Unsupported realtime media provider kind: {provider_kind}")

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
    "DIRECT_PRIMARY_PROVIDER_KIND",
    "MixedRealtimeMediaProvider",
    "RECORDING_PROVIDER_KIND",
    "RealtimeMediaProvider",
    "get_realtime_media_provider",
]
