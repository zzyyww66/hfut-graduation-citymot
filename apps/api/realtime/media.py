from __future__ import annotations

import json
import logging
import math
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models import RecordingSegment
from apps.api.realtime import HLS_MEDIA_PROFILES
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class RealtimeHlsProfileState:
    profile: str
    status: str
    playlist_path: Path
    asset_names: tuple[str, ...]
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


class RecordingSegmentHlsProvider:
    def __init__(
        self,
        *,
        hls_root: Path | None = None,
        playlist_length: int | None = None,
    ) -> None:
        settings = get_settings()
        self._hls_root = (hls_root or settings.realtime_hls_root).resolve()
        self._playlist_length = playlist_length or settings.realtime_hls_playlist_length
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
    ) -> RealtimeHlsSessionState:
        if stream_session_id is None:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=None,
                status="unavailable",
                error="No active stream session is available for realtime media",
            )

        source_segments = self._list_source_segments(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
        )
        if not source_segments:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                status="unavailable",
                error="No recording segments are available for realtime media",
            )

        stream_root = self._hls_root / camera_slug / str(stream_session_id)
        stream_root.mkdir(parents=True, exist_ok=True)

        profiles: dict[str, RealtimeHlsProfileState] = {}
        errors: list[str] = []
        for profile in HLS_MEDIA_PROFILES:
            profile_root = stream_root / profile
            try:
                profiles[profile] = self._materialize_profile(
                    profile_root=profile_root,
                    profile=profile,
                    source_segments=source_segments,
                )
            except RuntimeError as error:
                LOGGER.exception(
                    "Failed to materialize realtime %s HLS for camera %s stream session %s",
                    profile,
                    camera_id,
                    stream_session_id,
                )
                playlist_path = profile_root / "index.m3u8"
                profiles[profile] = RealtimeHlsProfileState(
                    profile=profile,
                    status="degraded",
                    playlist_path=playlist_path,
                    asset_names=(),
                    error=str(error),
                )
                errors.append(str(error))

        latest_segment_end = max(
            (self._normalize_utc(segment.row.end_timestamp) for segment in source_segments),
            default=None,
        )
        return RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=stream_root,
            profiles=profiles,
            latest_segment_end=latest_segment_end,
            error="; ".join(errors) if errors else None,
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
    ) -> Path:
        if profile not in HLS_MEDIA_PROFILES:
            raise ValueError(f"Unsupported realtime media profile: {profile}")

        media_state = self.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
        )
        profile_state = media_state.profiles.get(profile)
        if profile_state is None or profile_state.status != "ready":
            raise ValueError(f"Realtime media is not ready for camera {camera_id} profile {profile}")

        if asset_name == "index.m3u8":
            candidate = profile_state.playlist_path
        else:
            candidate = profile_state.playlist_path.parent / asset_name

        if not candidate.exists() or not candidate.is_file():
            raise ValueError(f"Realtime media asset {asset_name} does not exist")
        return candidate

    def _materialize_profile(
        self,
        *,
        profile_root: Path,
        profile: str,
        source_segments: list[_SourceSegment],
    ) -> RealtimeHlsProfileState:
        profile_root.mkdir(parents=True, exist_ok=True)
        width, height = self._profile_dimensions[profile]
        playlist_entries: list[tuple[str, float]] = []

        for source_segment in source_segments:
            output_name = f"segment-{source_segment.segment_index:06d}.ts"
            output_path = profile_root / output_name
            self._ensure_transport_segment(
                source_segment=source_segment,
                output_path=output_path,
                width=width,
                height=height,
            )
            playlist_entries.append((output_name, source_segment.duration_seconds))

        if not playlist_entries:
            return RealtimeHlsProfileState(
                profile=profile,
                status="unavailable",
                playlist_path=profile_root / "index.m3u8",
                asset_names=(),
                error="No finalized recording segments were usable for realtime media",
            )

        playlist_path = profile_root / "index.m3u8"
        self._write_playlist(playlist_path, playlist_entries)
        return RealtimeHlsProfileState(
            profile=profile,
            status="ready",
            playlist_path=playlist_path,
            asset_names=tuple(asset_name for asset_name, _duration in playlist_entries),
        )

    def _ensure_transport_segment(
        self,
        *,
        source_segment: _SourceSegment,
        output_path: Path,
        width: int,
        height: int,
    ) -> None:
        if output_path.exists() and output_path.stat().st_mtime >= self._source_mtime(source_segment):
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
            "-i",
            str(frame_pattern),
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
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"ffmpeg failed for {source_segment.directory}: {completed.stderr.strip() or completed.stdout.strip()}"
            )

    def _write_playlist(self, playlist_path: Path, entries: list[tuple[str, float]]) -> None:
        target_duration = max(math.ceil(max(duration for _name, duration in entries)), 1)
        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            f"#EXT-X-TARGETDURATION:{target_duration}",
            "#EXT-X-MEDIA-SEQUENCE:0",
        ]
        for asset_name, duration in entries:
            lines.append(f"#EXTINF:{duration:.3f},")
            lines.append(asset_name)
        lines.append("#EXT-X-ENDLIST")
        playlist_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _list_source_segments(
        self,
        db: Session,
        *,
        camera_id: int,
        stream_session_id: int,
    ) -> list[_SourceSegment]:
        rows = db.scalars(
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

    def _source_mtime(self, source_segment: _SourceSegment) -> float:
        timestamps = [source_segment.directory.stat().st_mtime]
        metadata_path = source_segment.directory / "metadata.json"
        if metadata_path.exists():
            timestamps.append(metadata_path.stat().st_mtime)
        for frame_path in source_segment.directory.glob("frame-*.jpg"):
            timestamps.append(frame_path.stat().st_mtime)
        return max(timestamps)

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
        profiles = {
            profile: RealtimeHlsProfileState(
                profile=profile,
                status=status,
                playlist_path=(stream_root or self._hls_root / camera_slug / "missing-session") / profile / "index.m3u8",
                asset_names=(),
                error=error,
            )
            for profile in HLS_MEDIA_PROFILES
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


__all__ = [
    "RealtimeHlsProfileState",
    "RealtimeHlsSessionState",
    "RecordingSegmentHlsProvider",
]
