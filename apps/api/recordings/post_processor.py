"""Background precompute of HLS transport segments for finalized recordings (A10).

Historical playback used to reconvert every recording segment the first
time a user scrolled onto it. That meant the history dashboard's first
frame budget was being spent in the request path on a fresh ffmpeg run
for each segment in the window.

This module hooks into the recorder's finalize path: once a segment is
committed to disk, we queue it for background conversion into the two
transport streams the UI actually requests (tile + primary). The ffmpeg
fan-out is capped by the shared A6 ``run_bounded`` gate, so even with
14 cameras recording in parallel the post-processor can never starve
live ffmpeg work.

The request path remains intact: ``_ensure_transport_segment`` first
checks whether a precomputed .ts file is already on disk for the
requested dimensions; if so it hard-links (or copies) the file into
the session-specific playlist directory. When the precompute hasn't
caught up yet, the old ffmpeg conversion still runs as the slow path.

Precomputed artefacts live next to the original frame folder at
``{segment.local_path}/hls-{width}x{height}.ts`` so retention cleanup
that removes the folder also cleans them up automatically.
"""

from __future__ import annotations

import logging
import queue
import shutil
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable

from sqlalchemy import update

from apps.api.db.models import RecordingSegment
from apps.api.db.session import SessionLocal
from apps.api.platform.subprocess import SubprocessTimeoutError, run_bounded
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)

POOL_WORKERS = 2
DEFAULT_TIMEOUT_SECONDS = 30.0


def precomputed_transport_path(local_path: str | Path, *, width: int, height: int) -> Path:
    """Canonical location for the precomputed .ts file for a given profile."""

    return Path(local_path) / f"hls-{width}x{height}.ts"


class RecordingPostProcessor:
    """Finalize-triggered precompute of HLS transport segments."""

    def __init__(
        self,
        *,
        profile_dimensions: Iterable[tuple[int, int]] | None = None,
        queue_size: int | None = None,
        executor: ThreadPoolExecutor | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        settings = get_settings()
        self._profile_dimensions = tuple(
            profile_dimensions
            or (
                (settings.realtime_hls_tile_width, settings.realtime_hls_tile_height),
                (settings.realtime_hls_primary_width, settings.realtime_hls_primary_height),
            )
        )
        self._queue_size = queue_size or settings.recording_post_processor_queue_size
        self._queue: queue.Queue[int] = queue.Queue(maxsize=self._queue_size)
        self._executor = executor or ThreadPoolExecutor(
            max_workers=POOL_WORKERS,
            thread_name_prefix="citymot-recording-pp",
        )
        self._owned_executor = executor is None
        self._timeout_seconds = timeout_seconds
        self._dispatcher: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._inflight_lock = threading.Lock()
        self._inflight: set[int] = set()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._dispatcher is not None and self._dispatcher.is_alive():
            return
        self._stop_event.clear()
        dispatcher = threading.Thread(
            target=self._dispatch_loop,
            name="citymot-recording-pp-dispatcher",
            daemon=True,
        )
        self._dispatcher = dispatcher
        dispatcher.start()

    def stop(self, *, timeout: float = 10.0) -> None:
        self._stop_event.set()
        try:
            # Poke the queue so the dispatcher loop wakes up promptly.
            self._queue.put_nowait(-1)
        except queue.Full:
            # Already has work queued; stop_event is the authoritative signal.
            pass
        dispatcher = self._dispatcher
        self._dispatcher = None
        if dispatcher is not None:
            dispatcher.join(timeout=timeout)
        if self._owned_executor:
            self._executor.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------------
    # Submission / dispatch
    # ------------------------------------------------------------------

    def submit(self, segment_id: int) -> bool:
        """Queue ``segment_id`` for precompute. Drops oldest if full."""

        if segment_id < 0:
            return False
        if self._stop_event.is_set():
            return False
        try:
            self._queue.put_nowait(segment_id)
            return True
        except queue.Full:
            # Drop the oldest enqueued segment to keep up with live recording.
            try:
                _ = self._queue.get_nowait()
                self._queue.task_done()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(segment_id)
                return True
            except queue.Full:
                LOGGER.warning("recording post-processor queue persistently full; dropping segment %d", segment_id)
                return False

    def _dispatch_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                segment_id = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            if self._stop_event.is_set():
                self._queue.task_done()
                return
            if segment_id < 0:
                self._queue.task_done()
                continue
            with self._inflight_lock:
                if segment_id in self._inflight:
                    self._queue.task_done()
                    continue
                self._inflight.add(segment_id)
            future: Future = self._executor.submit(self._process_segment, segment_id)
            future.add_done_callback(self._after_segment)
            self._queue.task_done()

    def _after_segment(self, future: Future) -> None:
        try:
            segment_id = future.result()
        except Exception:
            LOGGER.exception("recording post-processor task failed")
            return
        if segment_id is None:
            return
        with self._inflight_lock:
            self._inflight.discard(int(segment_id))

    # ------------------------------------------------------------------
    # Per-segment work
    # ------------------------------------------------------------------

    def _process_segment(self, segment_id: int) -> int:
        try:
            with SessionLocal() as session:
                segment = session.get(RecordingSegment, segment_id)
                if segment is None:
                    return segment_id
                if segment.status != "finalized":
                    return segment_id
                if segment.hls_precomputed_at is not None:
                    return segment_id
                local_path = Path(segment.local_path)
                fps = float(segment.fps)
                frame_count = int(segment.frame_count)

            if not local_path.is_dir():
                LOGGER.debug("recording post-processor: segment dir missing %s", local_path)
                return segment_id
            if frame_count <= 0:
                return segment_id
            if not any(local_path.glob("frame-*.jpg")):
                return segment_id

            ok = True
            for width, height in self._profile_dimensions:
                try:
                    self._precompute_profile(
                        local_path=local_path,
                        width=width,
                        height=height,
                        fps=fps,
                        frame_count=frame_count,
                    )
                except SubprocessTimeoutError:
                    LOGGER.warning(
                        "recording post-processor: ffmpeg timed out for segment %d profile %dx%d",
                        segment_id,
                        width,
                        height,
                    )
                    ok = False
                except Exception:
                    LOGGER.warning(
                        "recording post-processor: ffmpeg failed for segment %d profile %dx%d",
                        segment_id,
                        width,
                        height,
                        exc_info=True,
                    )
                    ok = False

            if ok:
                try:
                    with SessionLocal() as session:
                        session.execute(
                            update(RecordingSegment)
                            .where(RecordingSegment.id == segment_id)
                            .values(hls_precomputed_at=datetime.now(UTC))
                        )
                        session.commit()
                except Exception:
                    LOGGER.warning(
                        "recording post-processor: failed to mark segment %d precomputed",
                        segment_id,
                        exc_info=True,
                    )
        finally:
            pass
        return segment_id

    def _precompute_profile(
        self,
        *,
        local_path: Path,
        width: int,
        height: int,
        fps: float,
        frame_count: int,
    ) -> None:
        output_path = precomputed_transport_path(local_path, width=width, height=height)
        if output_path.exists():
            return
        frame_pattern = local_path / "frame-%06d.jpg"
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-framerate",
            f"{max(fps, 1e-6):.6f}",
            "-start_number",
            "0",
            "-i",
            str(frame_pattern),
            "-frames:v",
            str(frame_count),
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
        result = run_bounded(command, kind="ffmpeg", timeout=self._timeout_seconds)
        if result.returncode != 0:
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise RuntimeError(
                (result.stderr or "").strip()
                or (result.stdout or "").strip()
                or "ffmpeg failed during recording precompute"
            )


def link_precomputed_transport(*, source: Path, target: Path) -> bool:
    """Materialise ``target`` from the precomputed ``source`` without rerunning ffmpeg.

    Prefers hard links so retention cleanup that deletes either file
    still has the other usable via COW. Falls back to ``shutil.copy2``
    on filesystems that forbid cross-device hard links.
    """

    if not source.is_file():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        try:
            target.unlink()
        except OSError:
            return False
    try:
        target.hardlink_to(source)
        return True
    except (OSError, NotImplementedError):
        try:
            shutil.copy2(source, target)
            return True
        except OSError:
            return False


_lock = threading.Lock()
_singleton: RecordingPostProcessor | None = None


def get_recording_post_processor() -> RecordingPostProcessor:
    global _singleton
    with _lock:
        if _singleton is None:
            _singleton = RecordingPostProcessor()
        return _singleton


def reset_recording_post_processor_for_tests() -> None:
    global _singleton
    with _lock:
        if _singleton is not None:
            _singleton.stop(timeout=2.0)
        _singleton = None


__all__ = [
    "RecordingPostProcessor",
    "get_recording_post_processor",
    "link_precomputed_transport",
    "precomputed_transport_path",
    "reset_recording_post_processor_for_tests",
]
