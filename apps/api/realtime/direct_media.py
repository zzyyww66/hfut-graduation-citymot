from __future__ import annotations

import logging
import math
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
from sqlalchemy.orm import Session

from apps.api.db.models import StreamSession
from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)

_DIRECT_SOURCE_TYPES = frozenset({"file", "simulated_edge"})


@dataclass(frozen=True)
class _SourceVideoProbe:
    path: Path
    fps: float
    frame_count: int
    duration_seconds: float


@dataclass(frozen=True)
class _LiveWindow:
    start_seconds: float
    end_seconds: float
    media_sequence: int

    @property
    def duration_seconds(self) -> float:
        return max(self.end_seconds - self.start_seconds, 0.0)


class SourceDirectPrimaryHlsProvider:
    def __init__(self, *, hls_root: Path | None = None) -> None:
        settings = get_settings()
        self._hls_root = (hls_root or settings.realtime_hls_root).resolve()
        self._segment_seconds = settings.realtime_hls_segment_seconds
        self._playlist_length = settings.realtime_hls_playlist_length
        self._primary_width = settings.realtime_hls_primary_width
        self._primary_height = settings.realtime_hls_primary_height
        self._cache_ttl_seconds = max(float(self._segment_seconds), 1.0)
        self._asset_retention_seconds = max(float(settings.realtime_media_ticket_ttl_seconds), self._cache_ttl_seconds)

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
        if profile != "primary":
            raise ValueError(f"Unsupported direct realtime media profile: {profile}")

        if stream_session_id is None:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=None,
                status="unavailable",
                error="No active stream session is available for realtime media",
            )

        stream_session = db.get(StreamSession, stream_session_id)
        if stream_session is None:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                status="degraded",
                error=f"Stream session {stream_session_id} does not exist",
            )

        try:
            source_path = self._resolve_source_path(stream_session)
            probe = self._probe_source_video(source_path)
            live_window = self._compute_live_window(probe=probe, started_at=stream_session.started_at)
            playlist_path = self._materialize_playlist(
                profile_root=self._profile_root(camera_slug, stream_session_id),
                probe=probe,
                live_window=live_window,
            )
            asset_names = self._playlist_asset_names(playlist_path)
            if not asset_names:
                raise RuntimeError("Direct primary media playlist contains no transport segments")
        except (OSError, RuntimeError, ValueError) as error:
            LOGGER.warning(
                "Failed to materialize direct primary realtime media for camera %s stream session %s: %s",
                camera_id,
                stream_session_id,
                error,
            )
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                status="degraded",
                error=str(error),
            )

        return RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=self._stream_root(camera_slug, stream_session_id),
            profiles={
                "primary": RealtimeHlsProfileState(
                    profile="primary",
                    status="ready",
                    playlist_path=playlist_path,
                    asset_names=asset_names,
                    provider_kind="direct_primary",
                )
            },
            latest_segment_end=self._normalize_utc(stream_session.started_at)
            + timedelta(seconds=live_window.end_seconds),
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
        if profile != "primary":
            raise ValueError(f"Unsupported direct realtime media profile: {profile}")

        if asset_name != "index.m3u8" and stream_session_id is not None:
            candidate = self._profile_root(camera_slug, stream_session_id) / asset_name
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
        profile_state = media_state.profiles["primary"]
        if profile_state.status == "degraded":
            raise RuntimeError(profile_state.error or f"Realtime media is degraded for camera {camera_id} profile {profile}")
        if profile_state.status != "ready":
            raise ValueError(f"Realtime media is not ready for camera {camera_id} profile {profile}")

        candidate = profile_state.playlist_path if asset_name == "index.m3u8" else profile_state.playlist_path.parent / asset_name
        if asset_name != "index.m3u8" and asset_name not in profile_state.asset_names:
            raise ValueError(f"Realtime media asset {asset_name} does not exist")

        try:
            exists = candidate.exists() and candidate.is_file()
        except OSError as error:
            raise RuntimeError(str(error)) from error
        if not exists:
            raise ValueError(f"Realtime media asset {asset_name} does not exist")
        return candidate

    def _stream_root(self, camera_slug: str, stream_session_id: int) -> Path:
        return self._hls_root / "_direct" / camera_slug / str(stream_session_id)

    def _profile_root(self, camera_slug: str, stream_session_id: int) -> Path:
        return self._stream_root(camera_slug, stream_session_id) / "primary"

    def _resolve_source_path(self, stream_session: StreamSession) -> Path:
        normalized_source = dict(stream_session.normalized_source or {})
        source_type = str(normalized_source.get("source_type", "")).strip()
        if source_type not in _DIRECT_SOURCE_TYPES:
            raise ValueError(f"Direct primary media does not support source type {source_type!r}")

        resolved_uri = normalized_source.get("resolved_uri")
        if not isinstance(resolved_uri, str) or not resolved_uri.strip():
            raise ValueError("Direct primary media requires a normalized source path")

        source_path = Path(resolved_uri).expanduser().resolve(strict=False)
        if not source_path.exists():
            raise OSError(f"Direct primary media source does not exist: {source_path}")
        if not source_path.is_file():
            raise OSError(f"Direct primary media source is not a file: {source_path}")
        return source_path

    def _probe_source_video(self, source_path: Path) -> _SourceVideoProbe:
        capture = cv2.VideoCapture(str(source_path))
        try:
            if not capture.isOpened():
                raise OSError(f"Direct primary media could not open source video: {source_path}")

            fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        finally:
            capture.release()

        if not math.isfinite(fps) or fps <= 0:
            raise OSError(f"Direct primary media could not probe FPS for source video: {source_path}")
        if frame_count <= 0:
            raise OSError(f"Direct primary media could not probe frame count for source video: {source_path}")

        duration_seconds = frame_count / fps
        if not math.isfinite(duration_seconds) or duration_seconds <= 0:
            raise OSError(f"Direct primary media could not probe duration for source video: {source_path}")

        return _SourceVideoProbe(
            path=source_path,
            fps=fps,
            frame_count=frame_count,
            duration_seconds=duration_seconds,
        )

    def _compute_live_window(self, *, probe: _SourceVideoProbe, started_at: datetime) -> _LiveWindow:
        target_offset_seconds = max((self._utcnow() - self._normalize_utc(started_at)).total_seconds(), 0.0)
        end_seconds = min(target_offset_seconds, probe.duration_seconds)
        start_seconds = max(
            0.0,
            end_seconds - float(self._segment_seconds * self._playlist_length),
        )
        if end_seconds <= 0.0:
            raise ValueError("Direct primary media live window is empty")
        return _LiveWindow(
            start_seconds=start_seconds,
            end_seconds=end_seconds,
            media_sequence=max(int(math.floor(start_seconds / self._segment_seconds)), 0),
        )

    def _materialize_playlist(
        self,
        *,
        profile_root: Path,
        probe: _SourceVideoProbe,
        live_window: _LiveWindow,
    ) -> Path:
        playlist_path = profile_root / "index.m3u8"
        if self._cached_playlist_usable(playlist_path):
            return playlist_path

        profile_root.mkdir(parents=True, exist_ok=True)
        gop_size = max(int(round(probe.fps * self._segment_seconds)), 1)
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{live_window.start_seconds:.6f}",
            "-i",
            str(probe.path),
            "-t",
            f"{live_window.duration_seconds:.6f}",
            "-vf",
            (
                f"scale={self._primary_width}:{self._primary_height}:force_original_aspect_ratio=decrease,"
                f"pad={self._primary_width}:{self._primary_height}:(ow-iw)/2:(oh-ih)/2:black"
            ),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-g",
            str(gop_size),
            "-sc_threshold",
            "0",
            "-force_key_frames",
            f"expr:gte(t,n_forced*{float(self._segment_seconds):.6f})",
            "-f",
            "hls",
            "-start_number",
            str(live_window.media_sequence),
            "-hls_time",
            str(self._segment_seconds),
            "-hls_list_size",
            str(self._playlist_length),
            "-hls_flags",
            "omit_endlist",
            "-hls_segment_filename",
            str(profile_root / "segment-%06d.ts"),
            str(playlist_path),
        ]
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                completed.stderr.strip()
                or completed.stdout.strip()
                or "ffmpeg failed while building direct primary HLS"
            )
        if not playlist_path.exists():
            raise RuntimeError("Direct primary media playlist was not created")
        self._normalize_live_playlist(playlist_path)
        self._cleanup_profile_assets(
            profile_root,
            active_asset_names=set(self._playlist_asset_names(playlist_path)),
        )
        return playlist_path

    def _cached_playlist_usable(self, playlist_path: Path) -> bool:
        try:
            if not playlist_path.exists() or not playlist_path.is_file():
                return False
            age_seconds = self._utcnow().timestamp() - playlist_path.stat().st_mtime
            if age_seconds >= self._cache_ttl_seconds:
                return False
            playlist_lines = self._playlist_lines(playlist_path)
            if self._playlist_target_duration_from_lines(playlist_lines) < 1:
                return False
            if any(line == "#EXT-X-ENDLIST" for line in playlist_lines):
                return False
            asset_names = self._playlist_asset_names_from_lines(playlist_lines)
            if not asset_names:
                return False
            return all((playlist_path.parent / asset_name).exists() for asset_name in asset_names)
        except (OSError, ValueError):
            return False

    def _playlist_asset_names(self, playlist_path: Path) -> tuple[str, ...]:
        return self._playlist_asset_names_from_lines(self._playlist_lines(playlist_path))

    def _playlist_lines(self, playlist_path: Path) -> list[str]:
        return [line.strip() for line in playlist_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _playlist_asset_names_from_lines(self, playlist_lines: list[str]) -> tuple[str, ...]:
        return tuple(line for line in playlist_lines if not line.startswith("#"))

    def _playlist_target_duration_from_lines(self, playlist_lines: list[str]) -> int:
        for line in playlist_lines:
            if line.startswith("#EXT-X-TARGETDURATION:"):
                return int(line.split(":", 1)[1])
        raise ValueError("Direct primary media playlist is missing #EXT-X-TARGETDURATION")

    def _playlist_extinf_durations(self, playlist_lines: list[str]) -> list[float]:
        durations: list[float] = []
        for line in playlist_lines:
            if not line.startswith("#EXTINF:"):
                continue
            raw_duration = line.split(":", 1)[1].rstrip(",")
            durations.append(float(raw_duration))
        return durations

    def _normalize_live_playlist(self, playlist_path: Path) -> None:
        playlist_lines = self._playlist_lines(playlist_path)
        extinf_durations = self._playlist_extinf_durations(playlist_lines)
        target_duration = max(
            1,
            math.ceil(max(extinf_durations, default=float(self._segment_seconds))),
        )

        normalized_lines: list[str] = []
        target_duration_written = False
        for line in playlist_lines:
            if line.startswith("#EXT-X-TARGETDURATION:"):
                normalized_lines.append(f"#EXT-X-TARGETDURATION:{target_duration}")
                target_duration_written = True
                continue
            if line == "#EXT-X-ENDLIST":
                continue
            normalized_lines.append(line)

        if not target_duration_written:
            insertion_index = 0
            for index, line in enumerate(normalized_lines):
                insertion_index = index + 1
                if line.startswith("#EXT-X-VERSION:"):
                    break
            normalized_lines.insert(insertion_index, f"#EXT-X-TARGETDURATION:{target_duration}")

        playlist_path.write_text("\n".join(normalized_lines) + "\n", encoding="utf-8")

    def _cleanup_profile_assets(self, profile_root: Path, *, active_asset_names: set[str]) -> None:
        now_timestamp = self._utcnow().timestamp()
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

    def _empty_state(
        self,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        status: str,
        error: str,
    ) -> RealtimeHlsSessionState:
        stream_root = None if stream_session_id is None else self._stream_root(camera_slug, stream_session_id)
        playlist_root = stream_root or (self._hls_root / "_direct" / camera_slug / "missing-session")
        return RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=stream_root,
            profiles={
                "primary": RealtimeHlsProfileState(
                    profile="primary",
                    status=status,
                    playlist_path=playlist_root / "primary" / "index.m3u8",
                    asset_names=(),
                    provider_kind="direct_primary",
                    error=error,
                )
            },
            latest_segment_end=None,
            error=error,
        )

    def _normalize_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def _utcnow(self) -> datetime:
        return datetime.now(UTC)


__all__ = ["SourceDirectPrimaryHlsProvider"]
