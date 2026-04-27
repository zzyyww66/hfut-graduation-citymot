from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session

from apps.api.history.media import HistorySegmentHlsProvider
from apps.api.realtime.media import RealtimeHlsSessionState


class HistoryMediaProvider(Protocol):
    def materialize_window(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> RealtimeHlsSessionState:
        ...

    def resolve_asset_path(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        window_start: datetime,
        window_end: datetime,
        asset_name: str,
    ) -> Path:
        ...

    def resolve_window_stream_session_id(
        self,
        db: Session,
        *,
        camera_id: int,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> int | None:
        ...


_HISTORY_MEDIA_PROVIDER = HistorySegmentHlsProvider()


def get_history_media_provider() -> HistoryMediaProvider:
    return _HISTORY_MEDIA_PROVIDER
