from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models import RecordingSegment
from apps.api.platform.subprocess import run_bounded
from apps.api.realtime import HLS_MEDIA_PROFILES
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class RealtimeHlsProfileState:
    profile: str
    status: str
    playlist_path: Path
    asset_names: tuple[str, ...]
    provider_kind: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class RealtimeHlsSessionState:
    camera_id: int
    camera_slug: str
    stream_session_id: int | None
    stream_root: Path | None
    profiles: dict[str, RealtimeHlsProfileState]
    latest_segment_end: datetime | None
    error: str | None = None


@dataclass(frozen=True)
class _SourceSegment:
    row: RecordingSegment
    directory: Path
    metadata: dict[str, Any]

    @property
    def segment_index(self) -> int:
        return int(self.row.segment_index)

    @property
    def fps(self) -> float:
        raw_value = self.metadata.get("fps", self.row.fps)
        try:
            parsed = float(raw_value)
        except (TypeError, ValueError):
            parsed = float(self.row.fps)
        return parsed if parsed > 0 else max(float(self.row.fps), 1.0)

    @property
    def frame_count(self) -> int:
        raw_value = self.metadata.get("frame_count", self.row.frame_count)
        try:
            parsed = int(raw_value)
        except (TypeError, ValueError):
            parsed = int(self.row.frame_count)
        return parsed if parsed > 0 else max(int(self.row.frame_count), 0)

    @property
    def duration_seconds(self) -> float:
        start_value = self.metadata.get("start_timestamp")
        end_value = self.metadata.get("end_timestamp")
        if isinstance(start_value, str) and isinstance(end_value, str):
            try:
                start_at = datetime.fromisoformat(start_value)
                end_at = datetime.fromisoformat(end_value)
            except ValueError:
                pass
            else:
                if start_at.tzinfo is None:
                    start_at = start_at.replace(tzinfo=UTC)
                if end_at.tzinfo is None:
                    end_at = end_at.replace(tzinfo=UTC)
                return max((end_at - start_at).total_seconds(), 0.001)
        return max(float(self.row.duration_seconds), 0.001)

    @property
    def status(self) -> str:
        raw_value = self.metadata.get("status", self.row.status)
        return str(raw_value)

    @property
    def integrity_flag(self) -> str:
        raw_value = self.metadata.get("integrity_flag", self.row.integrity_flag)
        return str(raw_value)


@dataclass(frozen=True)
class _OutputSegment:
    source_segment: _SourceSegment
    output_name: str
    sequence_number: int
    start_frame: int
    frame_count: int
    duration_seconds: float


@dataclass(frozen=True)
class _CachedMaterialization:
    signature: tuple[object, ...]
    cached_at: datetime
    state: RealtimeHlsSessionState
    asset_sequences: dict[str, int]
    next_sequence_number: int


class RecordingSegmentHlsProvider:
    _state_cache: ClassVar[dict[tuple[object, ...], _CachedMaterialization]] = {}

    def __init__(
        self,
        *,
        hls_root: Path | None = None,
        playlist_length: int | None = None,
    ) -> None:
        settings = get_settings()
        self._hls_root = (hls_root or settings.realtime_hls_root).resolve()
        self._playlist_length = playlist_length or settings.realtime_hls_playlist_length
        self._segment_seconds = settings.realtime_hls_segment_seconds
        self._cache_ttl_seconds = max(float(self._segment_seconds), 1.0)
        self._asset_retention_seconds = max(float(settings.realtime_media_ticket_ttl_seconds), self._cache_ttl_seconds)
        self._profile_dimensions = {
            "tile": (settings.realtime_hls_tile_width, settings.realtime_hls_tile_height),
            "primary": (settings.realtime_hls_primary_width, settings.realtime_hls_primary_height),
        }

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
        if profile not in HLS_MEDIA_PROFILES:
            raise ValueError(f"Unsupported realtime media profile: {profile}")

        if stream_session_id is None:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=None,
                profile=profile,
                status="unavailable",
                error="No active stream session is available for realtime media",
            )

        cache_key = self._cache_key(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )
        source_rows = self._list_source_segment_rows(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
        )
        source_signature = self._build_source_signature(source_rows)
        cached = self._state_cache.get(cache_key)
        now = datetime.now(UTC)
        prior_asset_sequences = {} if cached is None else dict(cached.asset_sequences)
        next_sequence_number = 0 if cached is None else cached.next_sequence_number
        if (
            cached is not None
            and cached.signature == source_signature
            and (now - cached.cached_at).total_seconds() < self._cache_ttl_seconds
            and self._cached_state_usable(cached.state)
        ):
            return cached.state

        try:
            source_segments = self._list_source_segments(source_rows)
        except OSError as error:
            state = self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                status="degraded",
                error=str(error),
            )
            self._state_cache[cache_key] = _CachedMaterialization(
                signature=source_signature,
                cached_at=now,
                state=state,
                asset_sequences={},
                next_sequence_number=next_sequence_number,
            )
            return state
        if not source_segments:
            state = self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                status="unavailable",
                error="No recording segments are available for realtime media",
            )
            self._state_cache[cache_key] = _CachedMaterialization(
                signature=source_signature,
                cached_at=now,
                state=state,
                asset_sequences={},
                next_sequence_number=next_sequence_number,
            )
            return state

        stream_root = self._hls_root / camera_slug / str(stream_session_id)
        output_segments, asset_sequences, next_sequence_number = self._build_output_segments(
            source_segments,
            existing_asset_sequences=prior_asset_sequences,
            next_sequence_number=next_sequence_number,
        )
        try:
            stream_root.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            state = self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                status="degraded",
                error=str(error),
            )
            self._state_cache[cache_key] = _CachedMaterialization(
                signature=source_signature,
                cached_at=now,
                state=state,
                asset_sequences={},
                next_sequence_number=next_sequence_number,
            )
            return state

        profile_root = stream_root / profile
        error_message: str | None = None
        try:
            profile_state = self._materialize_profile(
                profile_root=profile_root,
                profile=profile,
                output_segments=output_segments,
            )
        except (OSError, RuntimeError) as error:
            LOGGER.exception(
                "Failed to materialize realtime %s HLS for camera %s stream session %s",
                profile,
                camera_id,
                stream_session_id,
            )
            error_message = str(error)
            profile_state = RealtimeHlsProfileState(
                profile=profile,
                status="degraded",
                playlist_path=profile_root / "index.m3u8",
                asset_names=(),
                provider_kind="recording",
                error=error_message,
            )

        latest_segment_end = max(
            (self._normalize_utc(segment.row.end_timestamp) for segment in source_segments),
            default=None,
        )
        state = RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=stream_root,
            profiles={profile: profile_state},
            latest_segment_end=latest_segment_end,
            error=error_message,
        )
        self._state_cache[cache_key] = _CachedMaterialization(
            signature=source_signature,
            cached_at=now,
            state=state,
            asset_sequences=asset_sequences,
            next_sequence_number=next_sequence_number,
        )
        return state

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
        del provider_kind
        if profile not in HLS_MEDIA_PROFILES:
            raise ValueError(f"Unsupported realtime media profile: {profile}")

        if stream_session_id is None:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=None,
                profile=profile,
                status="unavailable",
                error="No active stream session is available for realtime media",
            )

        cache_key = self._cache_key(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )
        source_rows = self._list_source_segment_rows(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
        )
        source_signature = self._build_source_signature(source_rows)
        cached = self._state_cache.get(cache_key)
        if cached is not None and cached.signature == source_signature:
            cached_profile_state = cached.state.profiles.get(profile)
            if cached_profile_state is not None and cached_profile_state.status == "degraded":
                return cached.state
            if self._cached_state_usable(cached.state):
                return cached.state

        try:
            source_segments = self._list_source_segments(source_rows)
        except OSError as error:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                status="degraded",
                error=str(error),
            )

        if not source_segments:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                status="unavailable",
                error="No recording segments are available for realtime media",
            )

        stream_root = self._hls_root / camera_slug / str(stream_session_id)
        playlist_path = self._profile_root(camera_slug, stream_session_id, profile) / "index.m3u8"
        asset_names = self._playlist_asset_names(playlist_path) if self._playlist_exists(playlist_path) else ()
        latest_segment_end = max(
            (self._normalize_utc(segment.row.end_timestamp) for segment in source_segments),
            default=None,
        )
        return RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=stream_root,
            profiles={
                profile: RealtimeHlsProfileState(
                    profile=profile,
                    status="ready",
                    playlist_path=playlist_path,
                    asset_names=asset_names,
                    provider_kind="recording",
                )
            },
            latest_segment_end=latest_segment_end,
            error=None,
        )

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
        if profile not in HLS_MEDIA_PROFILES:
            raise ValueError(f"Unsupported realtime media profile: {profile}")

        if asset_name != "index.m3u8" and stream_session_id is not None:
            candidate = self._profile_root(camera_slug, stream_session_id, profile) / asset_name
            try:
                exists = candidate.exists() and candidate.is_file()
            except OSError as error:
                raise RuntimeError(str(error)) from error
            if exists:
                return candidate

        media_state = self.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
            provider_kind=provider_kind,
        )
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
                provider_kind="recording",
                error="No finalized recording segments were usable for realtime media",
            )

        live_window_segments = output_segments[-self._playlist_length :]
        self._cleanup_profile_assets(
            profile_root,
            active_asset_names={output_segment.output_name for output_segment in live_window_segments},
        )
        for output_segment in live_window_segments:
            output_path = profile_root / output_segment.output_name
            self._ensure_transport_segment(
                output_segment=output_segment,
                output_path=output_path,
                width=width,
                height=height,
            )

        playlist_entries = [
            (output_segment.output_name, output_segment.duration_seconds)
            for output_segment in live_window_segments
        ]
        media_sequence = live_window_segments[0].sequence_number

        playlist_path = profile_root / "index.m3u8"
        self._write_playlist(
            playlist_path,
            playlist_entries=playlist_entries,
            media_sequence=media_sequence,
        )
        return RealtimeHlsProfileState(
            profile=profile,
            status="ready",
            playlist_path=playlist_path,
            asset_names=tuple(output_segment.output_name for output_segment in live_window_segments),
            provider_kind="recording",
        )

    def _ensure_transport_segment(
        self,
        *,
        output_segment: _OutputSegment,
        output_path: Path,
        width: int,
        height: int,
    ) -> None:
        source_segment = output_segment.source_segment
        if output_path.exists():
            # Finalized recording segments are immutable once published, so an
            # existing transport segment can be reused without rescanning every
            # source frame file on each dashboard refresh.
            if source_segment.status == "finalized":
                return
            if output_path.stat().st_mtime >= self._source_mtime(source_segment):
                return

        # A10 fast path: the recording post-processor may have already produced
        # a full-segment transport file at the canonical precompute location.
        # That only helps when the requested window covers the entire segment
        # and the profile dimensions match, but those are the common cases for
        # history replay.
        if self._try_link_precomputed(output_segment, output_path, width=width, height=height):
            return

        frame_pattern = source_segment.directory / "frame-%06d.jpg"
        if not any(source_segment.directory.glob("frame-*.jpg")):
            raise RuntimeError(f"Recording segment {source_segment.directory} has no frame files")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-framerate",
            f"{source_segment.fps:.6f}",
            "-start_number",
            str(output_segment.start_frame),
            "-i",
            str(frame_pattern),
            "-frames:v",
            str(output_segment.frame_count),
            "-vf",
            (
                f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black"
            ),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-f",
            "mpegts",
            str(output_path),
        ]
        completed = run_bounded(command, kind="ffmpeg", timeout=30.0)
        if completed.returncode != 0:
            raise RuntimeError(
                f"ffmpeg failed for {source_segment.directory}: {completed.stderr.strip() or completed.stdout.strip()}"
            )

    def _try_link_precomputed(
        self,
        output_segment: _OutputSegment,
        output_path: Path,
        *,
        width: int,
        height: int,
    ) -> bool:
        """Reuse a post-processor artefact when the requested range matches."""

        source_segment = output_segment.source_segment
        row = source_segment.row
        if getattr(row, "hls_precomputed_at", None) is None:
            return False
        if source_segment.status != "finalized":
            return False
        if output_segment.start_frame != 0:
            return False
        if output_segment.frame_count != source_segment.frame_count:
            return False

        from apps.api.recordings.post_processor import (
            link_precomputed_transport,
            precomputed_transport_path,
        )

        candidate = precomputed_transport_path(
            source_segment.directory, width=width, height=height
        )
        return link_precomputed_transport(source=candidate, target=output_path)

    def _write_playlist(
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
            f"#EXT-X-TARGETDURATION:{target_duration}",
            f"#EXT-X-MEDIA-SEQUENCE:{media_sequence}",
        ]
        for asset_name, duration in playlist_entries:
            lines.append(f"#EXTINF:{duration:.3f},")
            lines.append(asset_name)
        playlist_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _build_output_segments(
        self,
        source_segments: list[_SourceSegment],
        *,
        existing_asset_sequences: dict[str, int],
        next_sequence_number: int,
    ) -> tuple[list[_OutputSegment], dict[str, int], int]:
        output_segments: list[_OutputSegment] = []
        active_asset_sequences = dict(existing_asset_sequences)
        for source_segment in source_segments:
            frames_per_segment = max(int(round(source_segment.fps * self._segment_seconds)), 1)
            total_frames = max(source_segment.frame_count, 1)
            chunk_index = 0
            for start_frame in range(0, total_frames, frames_per_segment):
                frame_count = min(frames_per_segment, total_frames - start_frame)
                output_name = f"segment-{source_segment.segment_index:06d}-part-{chunk_index:06d}.ts"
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
        live_window_asset_names = {
            output_segment.output_name
            for output_segment in output_segments[-self._playlist_length :]
        }
        return (
            output_segments,
            {
                asset_name: active_asset_sequences[asset_name]
                for asset_name in live_window_asset_names
            },
            next_sequence_number,
        )

    def _list_source_segment_rows(
        self,
        db: Session,
        *,
        camera_id: int,
        stream_session_id: int,
    ) -> list[RecordingSegment]:
        return db.scalars(
            select(RecordingSegment)
            .where(
                RecordingSegment.camera_id == camera_id,
                RecordingSegment.stream_session_id == stream_session_id,
                RecordingSegment.status == "finalized",
                RecordingSegment.integrity_flag == "ok",
                RecordingSegment.frame_count > 0,
            )
            .order_by(RecordingSegment.segment_index.desc(), RecordingSegment.id.desc())
            .limit(self._playlist_length)
        ).all()

    def _list_source_segments(self, rows: list[RecordingSegment]) -> list[_SourceSegment]:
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

    def _build_source_signature(self, rows: list[RecordingSegment]) -> tuple[object, ...]:
        signature_items: list[object] = []
        for row in rows:
            signature_items.append(
                (
                    int(row.id),
                    int(row.segment_index),
                    str(row.local_path),
                    int(row.frame_count),
                    float(row.duration_seconds),
                    self._normalize_utc(row.start_timestamp).isoformat(),
                    self._normalize_utc(row.end_timestamp).isoformat(),
                    str(row.status),
                    str(row.integrity_flag),
                )
            )
        return tuple(signature_items)

    def _read_metadata(self, directory: Path) -> dict[str, Any]:
        metadata_path = directory / "metadata.json"
        if not metadata_path.exists() or not metadata_path.is_file():
            return {}
        try:
            raw_value = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            LOGGER.warning("Failed to read realtime media metadata from %s", metadata_path, exc_info=True)
            return {}
        return raw_value if isinstance(raw_value, dict) else {}

    def _playlist_exists(self, playlist_path: Path) -> bool:
        try:
            return playlist_path.exists() and playlist_path.is_file()
        except OSError:
            return False

    def _playlist_asset_names(self, playlist_path: Path) -> tuple[str, ...]:
        try:
            return self._playlist_asset_names_from_lines(self._playlist_lines(playlist_path))
        except OSError:
            return ()

    def _playlist_lines(self, playlist_path: Path) -> list[str]:
        return [line.strip() for line in playlist_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _playlist_asset_names_from_lines(self, playlist_lines: list[str]) -> tuple[str, ...]:
        return tuple(line for line in playlist_lines if not line.startswith("#"))

    def _source_mtime(self, source_segment: _SourceSegment) -> float:
        timestamps = [source_segment.directory.stat().st_mtime]
        metadata_path = source_segment.directory / "metadata.json"
        if metadata_path.exists():
            timestamps.append(metadata_path.stat().st_mtime)
        for frame_path in source_segment.directory.glob("frame-*.jpg"):
            timestamps.append(frame_path.stat().st_mtime)
        return max(timestamps)

    def _cache_key(
        self,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int,
        profile: str,
    ) -> tuple[object, ...]:
        return (
            str(self._hls_root),
            camera_id,
            camera_slug,
            stream_session_id,
            profile,
            self._playlist_length,
            self._segment_seconds,
            self._profile_dimensions[profile],
        )

    def _cached_state_usable(self, state: RealtimeHlsSessionState) -> bool:
        for profile_state in state.profiles.values():
            if profile_state.status != "ready":
                continue
            try:
                playlist_exists = profile_state.playlist_path.exists() and profile_state.playlist_path.is_file()
            except OSError:
                return False
            if not playlist_exists:
                return False
            for asset_name in profile_state.asset_names:
                asset_path = profile_state.playlist_path.parent / asset_name
                try:
                    asset_exists = asset_path.exists() and asset_path.is_file()
                except OSError:
                    return False
                if not asset_exists:
                    return False
        return True

    def _cleanup_profile_assets(self, profile_root: Path, *, active_asset_names: set[str]) -> None:
        now_timestamp = datetime.now(UTC).timestamp()
        for asset_path in profile_root.glob("segment-*.ts"):
            if asset_path.name in active_asset_names:
                continue
            try:
                age_seconds = now_timestamp - asset_path.stat().st_mtime
            except OSError:
                continue
            if age_seconds < self._asset_retention_seconds:
                continue
            asset_path.unlink(missing_ok=True)

    def _profile_root(self, camera_slug: str, stream_session_id: int, profile: str) -> Path:
        return self._hls_root / camera_slug / str(stream_session_id) / profile

    def _empty_state(
        self,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        status: str,
        error: str,
    ) -> RealtimeHlsSessionState:
        stream_root = None if stream_session_id is None else self._hls_root / camera_slug / str(stream_session_id)
        profiles = {
            profile: RealtimeHlsProfileState(
                profile=profile,
                status=status,
                playlist_path=(stream_root or self._hls_root / camera_slug / "missing-session") / profile / "index.m3u8",
                asset_names=(),
                provider_kind="recording",
                error=error,
            )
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

    def _normalize_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class LiveRecordingSegmentHlsProvider(RecordingSegmentHlsProvider):
    def _list_source_segment_rows(
        self,
        db: Session,
        *,
        camera_id: int,
        stream_session_id: int,
    ) -> list[RecordingSegment]:
        return db.scalars(
            select(RecordingSegment)
            .where(
                RecordingSegment.camera_id == camera_id,
                RecordingSegment.stream_session_id == stream_session_id,
                RecordingSegment.status.in_(("finalized", "writing")),
                RecordingSegment.integrity_flag == "ok",
                RecordingSegment.frame_count > 0,
            )
            .order_by(RecordingSegment.segment_index.desc(), RecordingSegment.id.desc())
            .limit(self._playlist_length)
        ).all()

    def _list_source_segments(self, rows: list[RecordingSegment]) -> list[_SourceSegment]:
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
            if source_segment.status not in {"finalized", "writing"}:
                continue
            if source_segment.integrity_flag != "ok" or source_segment.frame_count <= 0:
                continue
            segments.append(source_segment)
        return segments


__all__ = [
    "LiveRecordingSegmentHlsProvider",
    "RealtimeHlsProfileState",
    "RealtimeHlsSessionState",
    "RecordingSegmentHlsProvider",
]
