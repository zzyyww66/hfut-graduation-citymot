from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock

import cv2
from sqlalchemy.orm import Session

from apps.api.db.models import StreamSession
from apps.api.platform.subprocess import run_bounded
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


@dataclass(frozen=True)
class _PregenResult:
    """Cached result of a one-time ffmpeg pre-generation for a camera."""
    profile_root: Path
    segment_count: int
    segment_seconds: int
    duration_seconds: float


class SourceDirectPrimaryHlsProvider:
    """HLS provider that pre-generates ALL segments once, then serves a sliding m3u8 window.

    Original design: run ffmpeg every ~6s per camera (14 cameras = 140 ffmpeg/min, CPU explosion).
    New design: run ffmpeg ONCE per camera at first request, then only rewrite the m3u8 text file.
    """

    def __init__(self, *, hls_root: Path | None = None) -> None:
        settings = get_settings()
        self._hls_root = (hls_root or settings.realtime_hls_root).resolve()
        self._segment_seconds = settings.realtime_hls_segment_seconds
        self._playlist_length = settings.realtime_hls_playlist_length
        self._primary_width = settings.realtime_hls_primary_width
        self._primary_height = settings.realtime_hls_primary_height
        self._asset_retention_seconds = max(float(settings.realtime_media_ticket_ttl_seconds), 10.0)
        # Cache of pre-generated segments per (camera_slug, session_id).
        self._pregen_cache: dict[str, _PregenResult] = {}
        self._pregen_lock = Lock()
        # Per-key locks serialize pregen for the same camera/session so that
        # concurrent callers don't race to spawn duplicate ffmpeg pipelines;
        # different keys still run in parallel. Entries are short-lived: a
        # successful pregen populates `_pregen_cache` so subsequent callers
        # bypass the lock entirely.
        self._pregen_key_locks: dict[str, Lock] = {}
        # Probe results (fps / frame count / duration) for a given source file
        # never change for static demo assets, so cache them keyed by
        # (absolute path, mtime). Re-opening a 30-second MP4 just to read its
        # metadata costs ~100-500ms via cv2.VideoCapture; on a dashboard call
        # that fans out to 14 cameras the probes dominated the whole handler.
        self._probe_cache: dict[str, tuple[float, _SourceVideoProbe]] = {}
        self._probe_lock = Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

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
            pregen = self._ensure_segments_pregenerated(
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                probe=probe,
            )
            live_window = self._compute_live_window(probe=probe, started_at=stream_session.started_at)
            playlist_path = self._write_live_playlist(pregen, live_window)
            asset_names = self._playlist_asset_names(playlist_path)
            if not asset_names:
                raise RuntimeError("Direct primary media playlist contains no transport segments")
        except (OSError, RuntimeError, ValueError) as error:
            LOGGER.warning(
                "Failed to materialize direct realtime media for camera %s session %s profile %s: %s",
                camera_id,
                stream_session_id,
                profile,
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
                profile: RealtimeHlsProfileState(
                    profile=profile,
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
        # describe() is a lightweight check — just see if segments exist.
        return self.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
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
        profile_state = media_state.profiles.get(profile)
        if profile_state is None:
            raise ValueError(f"Realtime media is not ready for camera {camera_id} profile {profile}")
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

    # ------------------------------------------------------------------
    # Pre-generation: run ffmpeg ONCE per camera to create ALL segments
    # ------------------------------------------------------------------

    def _ensure_segments_pregenerated(
        self,
        *,
        camera_slug: str,
        stream_session_id: int,
        probe: _SourceVideoProbe,
    ) -> _PregenResult:
        cache_key = f"{camera_slug}:{stream_session_id}"

        with self._pregen_lock:
            cached = self._pregen_cache.get(cache_key)
            if cached is not None:
                # Verify at least one segment file still exists.
                seg0 = cached.profile_root / "segment-000000.ts"
                if seg0.exists():
                    return cached
            key_lock = self._pregen_key_locks.setdefault(cache_key, Lock())

        # Serialize concurrent pregen for the same key while keeping other keys
        # parallel. The ffmpeg run stays inside this per-key lock so two threads
        # never race to produce the same segment set.
        with key_lock:
            with self._pregen_lock:
                cached = self._pregen_cache.get(cache_key)
                if cached is not None:
                    seg0 = cached.profile_root / "segment-000000.ts"
                    if seg0.exists():
                        return cached

            profile_root = self._profile_root(camera_slug, stream_session_id)
            result = self._run_full_segmentation(profile_root=profile_root, probe=probe)

            with self._pregen_lock:
                self._pregen_cache[cache_key] = result
            return result

    def _run_full_segmentation(
        self,
        *,
        profile_root: Path,
        probe: _SourceVideoProbe,
    ) -> _PregenResult:
        """Run ffmpeg once to segment the ENTIRE source video into .ts files."""
        profile_root.mkdir(parents=True, exist_ok=True)
        marker = profile_root / ".pregen_done"

        # If already done (e.g. from a previous run), skip.
        expected_segments = max(int(math.ceil(probe.duration_seconds / self._segment_seconds)), 1)
        if marker.exists() and (profile_root / "segment-000000.ts").exists():
            return _PregenResult(
                profile_root=profile_root,
                segment_count=expected_segments,
                segment_seconds=self._segment_seconds,
                duration_seconds=probe.duration_seconds,
            )

        gop_size = max(int(round(probe.fps * self._segment_seconds)), 1)
        LOGGER.info(
            "Pre-generating %d HLS segments for %s (%.1fs @ %.0f fps)...",
            expected_segments,
            probe.path.name,
            probe.duration_seconds,
            probe.fps,
        )
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "error",
            "-y",
            "-i", str(probe.path),
            "-vf", (
                f"scale={self._primary_width}:{self._primary_height}:force_original_aspect_ratio=decrease,"
                f"pad={self._primary_width}:{self._primary_height}:(ow-iw)/2:(oh-ih)/2:black"
            ),
            "-an",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-pix_fmt", "yuv420p",
            "-g", str(gop_size),
            "-sc_threshold", "0",
            "-force_key_frames", f"expr:gte(t,n_forced*{float(self._segment_seconds):.6f})",
            "-f", "hls",
            "-start_number", "0",
            "-hls_time", str(self._segment_seconds),
            "-hls_list_size", "0",  # Keep ALL segments in the playlist
            "-hls_segment_filename", str(profile_root / "segment-%06d.ts"),
            str(profile_root / "_full_playlist.m3u8"),
        ]
        completed = run_bounded(command, kind="ffmpeg")
        if completed.returncode != 0:
            raise RuntimeError(
                completed.stderr.strip()
                or completed.stdout.strip()
                or "ffmpeg failed during full HLS pre-generation"
            )

        # Count actual segments produced.
        actual_segments = len(list(profile_root.glob("segment-*.ts")))
        if actual_segments == 0:
            raise RuntimeError("ffmpeg produced no transport segments during pre-generation")

        marker.write_text(f"{actual_segments}\n", encoding="utf-8")
        LOGGER.info("Pre-generated %d segments for %s", actual_segments, probe.path.name)

        return _PregenResult(
            profile_root=profile_root,
            segment_count=actual_segments,
            segment_seconds=self._segment_seconds,
            duration_seconds=probe.duration_seconds,
        )

    # ------------------------------------------------------------------
    # Live playlist: just write a small m3u8 pointing at pre-gen segments
    # ------------------------------------------------------------------

    def _write_live_playlist(self, pregen: _PregenResult, live_window: _LiveWindow) -> Path:
        """Write a live HLS playlist selecting a window of pre-generated segments.

        This is just string manipulation — no ffmpeg, no I/O beyond one small file write.
        """
        playlist_path = pregen.profile_root / "index.m3u8"

        start_seg = max(int(math.floor(live_window.start_seconds / pregen.segment_seconds)), 0)
        end_seg = max(int(math.ceil(live_window.end_seconds / pregen.segment_seconds)), start_seg + 1)
        # Clamp to available segments (loop-safe).
        end_seg = min(end_seg, pregen.segment_count)
        start_seg = max(0, end_seg - self._playlist_length)

        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            f"#EXT-X-TARGETDURATION:{pregen.segment_seconds}",
            f"#EXT-X-MEDIA-SEQUENCE:{start_seg}",
        ]
        for seg_idx in range(start_seg, end_seg):
            seg_file = f"segment-{seg_idx:06d}.ts"
            lines.append(f"#EXTINF:{pregen.segment_seconds}.000000,")
            lines.append(seg_file)

        # No #EXT-X-ENDLIST — browser treats this as a live stream.
        playlist_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return playlist_path

    # ------------------------------------------------------------------
    # Live window computation
    # ------------------------------------------------------------------

    def _compute_live_window(self, *, probe: _SourceVideoProbe, started_at: datetime) -> _LiveWindow:
        target_offset_seconds = max((self._utcnow() - self._normalize_utc(started_at)).total_seconds(), 0.0)

        # Loop within the video duration for demo replay sources.
        if probe.duration_seconds > 0:
            target_offset_seconds = target_offset_seconds % probe.duration_seconds

        end_seconds = min(target_offset_seconds, probe.duration_seconds)
        window_duration = float(self._segment_seconds * self._playlist_length)
        start_seconds = max(0.0, end_seconds - window_duration)
        if end_seconds <= 0.0:
            end_seconds = min(window_duration, probe.duration_seconds)
            start_seconds = 0.0
        return _LiveWindow(
            start_seconds=start_seconds,
            end_seconds=end_seconds,
            media_sequence=max(int(math.floor(start_seconds / self._segment_seconds)), 0),
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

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
        cache_key = str(source_path)
        try:
            mtime = source_path.stat().st_mtime
        except OSError:
            mtime = 0.0

        with self._probe_lock:
            cached = self._probe_cache.get(cache_key)
            if cached is not None and cached[0] == mtime:
                return cached[1]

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

        probe = _SourceVideoProbe(
            path=source_path,
            fps=fps,
            frame_count=frame_count,
            duration_seconds=duration_seconds,
        )
        with self._probe_lock:
            self._probe_cache[cache_key] = (mtime, probe)
        return probe

    def _playlist_asset_names(self, playlist_path: Path) -> tuple[str, ...]:
        lines = [line.strip() for line in playlist_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return tuple(line for line in lines if not line.startswith("#"))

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
