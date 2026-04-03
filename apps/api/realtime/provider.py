from __future__ import annotations

from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session

from apps.api.realtime.media import RecordingSegmentHlsProvider, RealtimeHlsSessionState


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


def get_realtime_media_provider() -> RealtimeMediaProvider:
    return RecordingSegmentHlsProvider()


__all__ = [
    "RealtimeMediaProvider",
    "get_realtime_media_provider",
]
