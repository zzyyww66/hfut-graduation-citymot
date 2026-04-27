from __future__ import annotations

import contextlib
from dataclasses import dataclass
import logging
import math
import shutil
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import ClassVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models import RecordingSegment
from apps.api.history import HISTORY_MEDIA_PROFILES
from apps.api.realtime.media import (
    RealtimeHlsProfileState,
    RealtimeHlsSessionState,
    RecordingSegmentHlsProvider,
    _CachedMaterialization,
    _OutputSegment,
    _SourceSegment,
)
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class _HistoryWindowSourceRow:
    id: int
    segment_index: int
    stream_session_id: int | None
    start_timestamp: datetime
    end_timestamp: datetime
    local_path: str
    fps: float
    frame_count: int
    duration_seconds: float
    status: str
    integrity_flag: str


@dataclass(frozen=True)
class _ResolvedHistoryWindow:
    normalized_start: datetime
    normalized_end: datetime
    effective_stream_session_id: int | None
    requested_cache_key: tuple[object, ...]
    effective_cache_key: tuple[object, ...]
    source_rows: list[_HistoryWindowSourceRow]
    source_signature: tuple[object, ...]


class HistorySegmentHlsProvider(RecordingSegmentHlsProvider):
    _state_cache: ClassVar[dict[tuple[object, ...], _CachedMaterialization]] = {}
    _state_cache_lock: ClassVar[threading.Lock] = threading.Lock()
    _camera_materialization_locks: ClassVar[tuple[threading.Lock, ...]] = tuple(
        threading.Lock() for _ in range(16)
    )
    _session_materialization_locks: ClassVar[tuple[threading.Lock, ...]] = tuple(
        threading.Lock() for _ in range(16)
    )

    def _empty_state(
        self,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        status: str,
        error: str,
    ) -> RealtimeHlsSessionState:
        stream_root = None if stream_session_id is None else self._hls_root / camera_slug / str(stream_session_id)
        profile_root_base = stream_root or self._hls_root / camera_slug / "missing-session"
        profiles = {
            profile: RealtimeHlsProfileState(
                profile=profile,
                status=status,
                playlist_path=profile_root_base / profile / "index.m3u8",
                asset_names=(),
                error=error,
            )
            for profile in HISTORY_MEDIA_PROFILES
        }
        return RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=stream_root,
            profiles=profiles,
            latest_segment_end=None,
            error=error,
        )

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
        normalized_start = self._normalize_utc(window_start)
        normalized_end = self._normalize_utc(window_end)
        if normalized_start >= normalized_end:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                status="unavailable",
                error="History media window is invalid",
            )

        resolved_window: _ResolvedHistoryWindow
        try:
            resolved_window = self._resolve_window_materialization(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                window_start=normalized_start,
                window_end=normalized_end,
            )
        finally:
            # History HLS materialization can invoke ffmpeg; release the caller's
            # transaction/connection before doing that expensive filesystem work.
            with contextlib.suppress(Exception):
                db.rollback()

        with self._camera_lock(camera_slug=camera_slug):
            with self._session_lock(
                camera_slug=camera_slug,
                stream_session_id=resolved_window.effective_stream_session_id,
            ):
                now = datetime.now(UTC)
                self._prune_stale_window_materializations(
                    camera_slug=camera_slug,
                    stream_session_id=resolved_window.effective_stream_session_id,
                    now=now,
                )
                with self._state_cache_lock:
                    cached = self._state_cache.get(resolved_window.effective_cache_key)
                    if resolved_window.requested_cache_key != resolved_window.effective_cache_key:
                        requested_cached = self._state_cache.get(resolved_window.requested_cache_key)
                        if (
                            requested_cached is not None
                            and requested_cached.state.stream_session_id
                            == resolved_window.effective_stream_session_id
                        ):
                            cached = requested_cached
                    prior_asset_sequences = {} if cached is None else dict(cached.asset_sequences)
                    next_sequence_number = 0 if cached is None else cached.next_sequence_number
                    if (
                        cached is not None
                        and cached.signature == resolved_window.source_signature
                        and self._cached_state_usable(cached.state)
                    ):
                        return cached.state

                source_segments = self._list_window_source_segments(resolved_window.source_rows)
                if not source_segments:
                    state = self._empty_state(
                        camera_id=camera_id,
                        camera_slug=camera_slug,
                        stream_session_id=resolved_window.effective_stream_session_id,
                        status="unavailable",
                        error="No recording segments overlap the requested history window",
                    )
                    self._store_cached_materialization(
                        cache_key=resolved_window.effective_cache_key,
                        alias_cache_keys=()
                        if resolved_window.requested_cache_key == resolved_window.effective_cache_key
                        else (resolved_window.requested_cache_key,),
                        materialization=_CachedMaterialization(
                            signature=resolved_window.source_signature,
                            cached_at=now,
                            state=state,
                            asset_sequences={},
                            next_sequence_number=next_sequence_number,
                        ),
                    )
                    return state

                stream_root = self._window_root(
                    camera_slug=camera_slug,
                    stream_session_id=resolved_window.effective_stream_session_id,
                    window_start=resolved_window.normalized_start,
                    window_end=resolved_window.normalized_end,
                )
                stream_root.mkdir(parents=True, exist_ok=True)

                output_segments, asset_sequences, next_sequence_number = self._build_output_segments(
                    source_segments,
                    window_start=resolved_window.normalized_start,
                    window_end=resolved_window.normalized_end,
                    existing_asset_sequences=prior_asset_sequences,
                    next_sequence_number=next_sequence_number,
                )
                profiles: dict[str, RealtimeHlsProfileState] = {}
                errors: list[str] = []
                for profile in HISTORY_MEDIA_PROFILES:
                    profile_root = stream_root / profile
                    try:
                        profiles[profile] = self._materialize_profile(
                            profile_root=profile_root,
                            profile=profile,
                            output_segments=output_segments,
                        )
                    except (OSError, RuntimeError) as error:
                        LOGGER.exception(
                            "Failed to materialize history %s HLS for camera %s window %s - %s",
                            profile,
                            camera_id,
                            resolved_window.normalized_start,
                            resolved_window.normalized_end,
                        )
                        profiles[profile] = RealtimeHlsProfileState(
                            profile=profile,
                            status="degraded",
                            playlist_path=profile_root / "index.m3u8",
                            asset_names=(),
                            error=str(error),
                        )
                        errors.append(str(error))
                latest_segment_end = max(
                    (self._normalize_utc(segment.row.end_timestamp) for segment in source_segments),
                    default=None,
                )
                state = RealtimeHlsSessionState(
                    camera_id=camera_id,
                    camera_slug=camera_slug,
                    stream_session_id=resolved_window.effective_stream_session_id,
                    stream_root=stream_root,
                    profiles=profiles,
                    latest_segment_end=latest_segment_end,
                    error="; ".join(errors) if errors else None,
                )
                self._store_cached_materialization(
                    cache_key=resolved_window.effective_cache_key,
                    alias_cache_keys=()
                    if resolved_window.requested_cache_key == resolved_window.effective_cache_key
                    else (resolved_window.requested_cache_key,),
                    materialization=_CachedMaterialization(
                        signature=resolved_window.source_signature,
                        cached_at=now,
                        state=state,
                        asset_sequences=asset_sequences,
                        next_sequence_number=next_sequence_number,
                    ),
                )
                return state

    def resolve_window_stream_session_id(
        self,
        db: Session,
        *,
        camera_id: int,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> int | None:
        normalized_start = self._normalize_utc(window_start)
        normalized_end = self._normalize_utc(window_end)
        if normalized_start >= normalized_end:
            return stream_session_id

        source_rows = self._list_window_source_segment_rows(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            window_start=normalized_start,
            window_end=normalized_end,
        )
        return self._select_effective_stream_session_id(
            source_rows,
            requested_stream_session_id=stream_session_id,
            window_start=normalized_start,
            window_end=normalized_end,
        )

    def _resolve_window_materialization(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> _ResolvedHistoryWindow:
        source_rows = self._list_window_source_segment_rows(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            window_start=window_start,
            window_end=window_end,
        )
        effective_stream_session_id = self._select_effective_stream_session_id(
            source_rows,
            requested_stream_session_id=stream_session_id,
            window_start=window_start,
            window_end=window_end,
        )
        if stream_session_id is None and effective_stream_session_id is not None:
            source_rows = [
                row
                for row in source_rows
                if row.stream_session_id == effective_stream_session_id
            ]
        return _ResolvedHistoryWindow(
            normalized_start=window_start,
            normalized_end=window_end,
            effective_stream_session_id=effective_stream_session_id,
            requested_cache_key=self._window_cache_key(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                window_start=window_start,
                window_end=window_end,
            ),
            effective_cache_key=self._window_cache_key(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=effective_stream_session_id,
                window_start=window_start,
                window_end=window_end,
            ),
            source_rows=source_rows,
            source_signature=self._window_source_signature(
                source_rows,
                window_start=window_start,
                window_end=window_end,
            ),
        )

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
        if profile not in HISTORY_MEDIA_PROFILES:
            raise ValueError(f"Unsupported history media profile: {profile}")

        normalized_start = self._normalize_utc(window_start)
        normalized_end = self._normalize_utc(window_end)
        if normalized_start >= normalized_end:
            raise ValueError(f"History media is not ready for camera {camera_id} profile {profile}")

        effective_stream_session_id = self.resolve_window_stream_session_id(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            window_start=normalized_start,
            window_end=normalized_end,
        )
        profile_root = self._window_root(
            camera_slug=camera_slug,
            stream_session_id=effective_stream_session_id,
            window_start=normalized_start,
            window_end=normalized_end,
        ) / profile
        existing_candidate = (
            profile_root / "index.m3u8"
            if asset_name == "index.m3u8"
            else profile_root / asset_name
        )
        if asset_name == "index.m3u8":
            if existing_candidate.exists() and existing_candidate.is_file():
                return existing_candidate
        else:
            playlist_path = profile_root / "index.m3u8"
            if (
                existing_candidate.exists()
                and existing_candidate.is_file()
                and playlist_path.exists()
                and playlist_path.is_file()
                and asset_name in self._playlist_asset_names(playlist_path)
            ):
                return existing_candidate

        media_state = self.materialize_window(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            window_start=normalized_start,
            window_end=normalized_end,
        )
        profile_state = media_state.profiles.get(profile)
        if profile_state is None:
            raise ValueError(f"History media is not ready for camera {camera_id} profile {profile}")
        if profile_state.status == "degraded":
            raise RuntimeError(profile_state.error or f"History media is degraded for camera {camera_id} profile {profile}")
        if profile_state.status != "ready":
            raise ValueError(f"History media is not ready for camera {camera_id} profile {profile}")

        candidate = (
            profile_state.playlist_path
            if asset_name == "index.m3u8"
            else profile_state.playlist_path.parent / asset_name
        )
        if asset_name != "index.m3u8" and asset_name not in profile_state.asset_names:
            raise ValueError(f"History media asset {asset_name} does not exist")
        if not candidate.exists() or not candidate.is_file():
            raise ValueError(f"History media asset {asset_name} does not exist")
        return candidate

    def _window_root(
        self,
        *,
        camera_slug: str,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> Path:
        session_token = "none" if stream_session_id is None else str(stream_session_id)
        start_token = self._window_token(window_start)
        end_token = self._window_token(window_end)
        return self._hls_root / "history" / camera_slug / session_token / f"{start_token}-{end_token}"

    def _window_cache_key(
        self,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> tuple[object, ...]:
        return (
            str(self._hls_root),
            "history",
            camera_id,
            camera_slug,
            "none" if stream_session_id is None else stream_session_id,
            self._window_token(window_start),
            self._window_token(window_end),
            self._segment_seconds,
            self._profile_dimensions["tile"],
            self._profile_dimensions["primary"],
        )

    def _window_source_signature(
        self,
        source_rows: list[_HistoryWindowSourceRow],
        *,
        window_start: datetime,
        window_end: datetime,
    ) -> tuple[object, ...]:
        return (
            self._window_token(window_start),
            self._window_token(window_end),
            *self._build_source_signature(source_rows),
        )

    def _window_token(self, value: datetime) -> str:
        return self._normalize_utc(value).strftime("%Y%m%dT%H%M%S.%fZ")

    def _history_cache_ttl(self) -> timedelta:
        settings = get_settings()
        ttl_seconds = max(float(settings.history_max_window_seconds), 1.0)
        ttl_seconds += max(float(settings.realtime_hls_segment_seconds), 1.0)
        return timedelta(seconds=ttl_seconds)

    def _prune_stale_window_materializations(
        self,
        *,
        camera_slug: str,
        stream_session_id: int | None,
        now: datetime,
    ) -> None:
        del stream_session_id
        ttl = self._history_cache_ttl()
        current_hls_root = str(self._hls_root)
        stale_roots: list[Path] = []
        with self._state_cache_lock:
            stale_cache_keys = [
                cache_key
                for cache_key, cached in self._state_cache.items()
                if len(cache_key) >= 5
                and cache_key[0] == current_hls_root
                and cache_key[1] == "history"
                and cache_key[3] == camera_slug
                and now - cached.cached_at >= ttl
            ]
            for cache_key in stale_cache_keys:
                cached = self._state_cache.pop(cache_key, None)
                if cached is None or cached.state.stream_root is None:
                    continue
                stale_roots.append(cached.state.stream_root)
        for stale_root in stale_roots:
            self._cleanup_window_root(stale_root)

        camera_root = self._hls_root / "history" / camera_slug
        if not camera_root.exists() or not camera_root.is_dir():
            return

        for session_root in camera_root.iterdir():
            if not session_root.is_dir():
                continue
            for candidate in session_root.iterdir():
                if not candidate.is_dir():
                    continue
                try:
                    modified_at = datetime.fromtimestamp(candidate.stat().st_mtime, tz=UTC)
                except OSError:
                    continue
                if now - modified_at >= ttl:
                    self._cleanup_window_root(candidate)

    def _cleanup_window_root(self, window_root: Path) -> None:
        with contextlib.suppress(OSError):
            shutil.rmtree(window_root, ignore_errors=True)
        parent = window_root.parent
        history_root = self._hls_root / "history"
        while parent != history_root and parent.exists():
            with contextlib.suppress(OSError):
                parent.rmdir()
            parent = parent.parent

    def _store_cached_materialization(
        self,
        *,
        cache_key: tuple[object, ...],
        alias_cache_keys: tuple[tuple[object, ...], ...] = (),
        materialization: _CachedMaterialization,
    ) -> None:
        with self._state_cache_lock:
            self._state_cache[cache_key] = materialization
            for alias_key in alias_cache_keys:
                self._state_cache[alias_key] = materialization

    def _session_lock(
        self,
        *,
        camera_slug: str,
        stream_session_id: int | None,
    ) -> threading.Lock:
        session_token = "none" if stream_session_id is None else str(stream_session_id)
        lock_key = (str(self._hls_root), "history", camera_slug, session_token)
        return self._session_materialization_locks[hash(lock_key) % len(self._session_materialization_locks)]

    def _camera_lock(self, *, camera_slug: str) -> threading.Lock:
        lock_key = (str(self._hls_root), "history", camera_slug)
        return self._camera_materialization_locks[hash(lock_key) % len(self._camera_materialization_locks)]

    def _list_window_source_segment_rows(
        self,
        db: Session,
        *,
        camera_id: int,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> list[_HistoryWindowSourceRow]:
        statement = (
            select(RecordingSegment)
            .where(
                RecordingSegment.camera_id == camera_id,
                RecordingSegment.start_timestamp < window_end,
                RecordingSegment.end_timestamp > window_start,
                RecordingSegment.status == "finalized",
                RecordingSegment.integrity_flag == "ok",
                RecordingSegment.frame_count > 0,
            )
            .order_by(
                RecordingSegment.start_timestamp.desc(),
                RecordingSegment.segment_index.desc(),
                RecordingSegment.id.desc(),
            )
        )
        if stream_session_id is not None:
            statement = statement.where(RecordingSegment.stream_session_id == stream_session_id)
        rows = db.scalars(statement).all()
        return [
            _HistoryWindowSourceRow(
                id=int(row.id),
                segment_index=int(row.segment_index),
                stream_session_id=None if row.stream_session_id is None else int(row.stream_session_id),
                start_timestamp=self._normalize_utc(row.start_timestamp),
                end_timestamp=self._normalize_utc(row.end_timestamp),
                local_path=str(row.local_path),
                fps=float(row.fps),
                frame_count=int(row.frame_count),
                duration_seconds=float(row.duration_seconds),
                status=str(row.status),
                integrity_flag=str(row.integrity_flag),
            )
            for row in rows
        ]

    def _select_effective_stream_session_id(
        self,
        source_rows: list[_HistoryWindowSourceRow],
        *,
        requested_stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> int | None:
        if requested_stream_session_id is not None:
            return requested_stream_session_id

        candidate_ids = {
            int(row.stream_session_id)
            for row in source_rows
            if row.stream_session_id is not None
        }
        if not candidate_ids:
            return None
        if len(candidate_ids) == 1:
            return next(iter(candidate_ids))

        overlap_totals: dict[int, float] = {candidate_id: 0.0 for candidate_id in candidate_ids}
        first_overlap_starts: dict[int, datetime] = {}
        for row in source_rows:
            if row.stream_session_id is None:
                continue
            overlap_start = max(self._normalize_utc(row.start_timestamp), window_start)
            overlap_end = min(self._normalize_utc(row.end_timestamp), window_end)
            overlap_seconds = max((overlap_end - overlap_start).total_seconds(), 0.0)
            if overlap_seconds <= 0:
                continue
            session_id = int(row.stream_session_id)
            overlap_totals[session_id] = overlap_totals.get(session_id, 0.0) + overlap_seconds
            previous_start = first_overlap_starts.get(session_id)
            if previous_start is None or overlap_start < previous_start:
                first_overlap_starts[session_id] = overlap_start

        return min(
            candidate_ids,
            key=lambda session_id: (
                -overlap_totals.get(session_id, 0.0),
                first_overlap_starts.get(session_id, window_end),
                session_id,
            ),
        )

    def _list_window_source_segments(
        self,
        rows: list[_HistoryWindowSourceRow],
    ) -> list[_SourceSegment]:
        segments: list[_SourceSegment] = []
        for row in reversed(rows):
            directory = Path(row.local_path)
            if not directory.exists() or not directory.is_dir():
                continue
            source_segment = _SourceSegment(
                row=row,
                directory=directory,
                metadata=self._read_metadata(directory),
            )
            if source_segment.status != "finalized" or source_segment.integrity_flag != "ok":
                continue
            segments.append(source_segment)
        return segments

    def _build_output_segments(
        self,
        source_segments: list[_SourceSegment],
        *,
        window_start: datetime,
        window_end: datetime,
        existing_asset_sequences: dict[str, int],
        next_sequence_number: int,
    ) -> tuple[list[_OutputSegment], dict[str, int], int]:
        output_segments: list[_OutputSegment] = []
        active_asset_sequences = dict(existing_asset_sequences)

        for source_segment in source_segments:
            frames_per_segment = max(int(round(source_segment.fps * self._segment_seconds)), 1)
            total_frames = max(source_segment.frame_count, 1)
            trimmed_frame_start, trimmed_frame_end = self._window_frame_bounds(
                source_segment,
                window_start=window_start,
                window_end=window_end,
            )
            if trimmed_frame_start >= trimmed_frame_end:
                continue
            source_token = f"{int(source_segment.row.id):06d}"
            chunk_index = 0

            for start_frame in range(trimmed_frame_start, trimmed_frame_end, frames_per_segment):
                frame_count = min(frames_per_segment, trimmed_frame_end - start_frame)
                output_name = f"segment-{source_token}-part-{chunk_index:06d}.ts"
                sequence_number = active_asset_sequences.get(output_name)
                if sequence_number is None:
                    sequence_number = next_sequence_number
                    next_sequence_number += 1
                    active_asset_sequences[output_name] = sequence_number
                output_segments.append(
                    _OutputSegment(
                        source_segment=source_segment,
                        output_name=output_name,
                        sequence_number=sequence_number,
                        start_frame=start_frame,
                        frame_count=frame_count,
                        duration_seconds=max(frame_count / source_segment.fps, 0.001),
                    )
                )
                chunk_index += 1

        return (
            output_segments,
            {
                asset_name: active_asset_sequences[asset_name]
                for asset_name in {output_segment.output_name for output_segment in output_segments}
            },
            next_sequence_number,
        )

    def _materialize_profile(
        self,
        *,
        profile_root: Path,
        profile: str,
        output_segments: list[_OutputSegment],
    ) -> RealtimeHlsProfileState:
        profile_root.mkdir(parents=True, exist_ok=True)
        width, height = self._profile_dimensions[profile]
        if not output_segments:
            return RealtimeHlsProfileState(
                profile=profile,
                status="unavailable",
                playlist_path=profile_root / "index.m3u8",
                asset_names=(),
                error="No finalized recording segments were usable for history media",
            )

        active_asset_names = {output_segment.output_name for output_segment in output_segments}
        self._cleanup_profile_assets(profile_root, active_asset_names=active_asset_names)
        for output_segment in output_segments:
            output_path = profile_root / output_segment.output_name
            self._ensure_transport_segment(
                output_segment=output_segment,
                output_path=output_path,
                width=width,
                height=height,
            )

        playlist_entries = [
            (output_segment.output_name, output_segment.duration_seconds)
            for output_segment in output_segments
        ]
        playlist_path = profile_root / "index.m3u8"
        self._write_history_playlist(
            playlist_path,
            playlist_entries=playlist_entries,
            media_sequence=output_segments[0].sequence_number,
        )
        return RealtimeHlsProfileState(
            profile=profile,
            status="ready",
            playlist_path=playlist_path,
            asset_names=tuple(output_segment.output_name for output_segment in output_segments),
        )

    def _window_frame_bounds(
        self,
        source_segment: _SourceSegment,
        *,
        window_start: datetime,
        window_end: datetime,
    ) -> tuple[int, int]:
        segment_start = self._normalize_utc(source_segment.row.start_timestamp)
        segment_end = self._normalize_utc(source_segment.row.end_timestamp)
        overlap_start = max(segment_start, window_start)
        overlap_end = min(segment_end, window_end)
        if overlap_start >= overlap_end:
            return 0, 0

        fps = max(source_segment.fps, 1e-6)
        total_frames = max(source_segment.frame_count, 1)
        start_frame = min(max(int(math.ceil((overlap_start - segment_start).total_seconds() * fps)), 0), total_frames)
        end_frame = min(max(int(math.ceil((overlap_end - segment_start).total_seconds() * fps)), 0), total_frames)
        if end_frame <= start_frame:
            end_frame = min(start_frame + 1, total_frames)
        return start_frame, end_frame

    def _write_history_playlist(
        self,
        playlist_path: Path,
        *,
        playlist_entries: list[tuple[str, float]],
        media_sequence: int,
    ) -> None:
        target_duration = max(math.ceil(max(duration for _name, duration in playlist_entries)), 1)
        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            "#EXT-X-PLAYLIST-TYPE:VOD",
            f"#EXT-X-TARGETDURATION:{target_duration}",
            f"#EXT-X-MEDIA-SEQUENCE:{media_sequence}",
        ]
        for asset_name, duration in playlist_entries:
            lines.append(f"#EXTINF:{duration:.3f},")
            lines.append(asset_name)
        lines.append("#EXT-X-ENDLIST")
        playlist_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _cached_state_usable(self, state: RealtimeHlsSessionState) -> bool:
        if any(profile_state.status != "ready" for profile_state in state.profiles.values()):
            return False
        return super()._cached_state_usable(state)

    def _normalize_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
