from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from itertools import chain
import math
from pathlib import Path
from threading import Lock, Thread

import cv2
from boxmot.utils.dataloaders.video import LazyDataLoader

from apps.api.db.models.devices import Camera
from apps.api.devices import SOURCE_TYPES
from apps.api.settings import get_settings


DEFAULT_FILE_REPLAY_FPS = 30.0
MIN_MEDIA_PROBE_FILE_SIZE_BYTES = 128


@dataclass(frozen=True)
class NormalizedSource:
    source_type: str
    resolved_uri: str
    health_state: str
    last_error: str | None
    connect_timeout_seconds: int | None = None

    def to_json(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class SourceProbe:
    health_state: str
    last_error: str | None
    stream: Iterator[object] | None = None
    frame_interval_seconds: float | None = None


@dataclass
class _ThreadedProbeAttempt:
    thread: Thread
    probe: SourceProbe | None = None
    error: Exception | None = None


class SourceAdapter(ABC):
    source_type: str

    @abstractmethod
    def normalize(self, camera: Camera) -> NormalizedSource:
        raise NotImplementedError

    @abstractmethod
    def exhausted_probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        raise NotImplementedError

    def probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        if normalized_source.health_state != "healthy":
            return SourceProbe(
                health_state=normalized_source.health_state,
                last_error=normalized_source.last_error,
            )

        return self._probe_source(normalized_source)

    def _probe_source(self, normalized_source: NormalizedSource) -> SourceProbe:
        stream = iter(LazyDataLoader(normalized_source.resolved_uri))
        first_frame = next(stream, None)
        if first_frame is None:
            return self._unavailable_probe(normalized_source)
        return SourceProbe(
            health_state="healthy",
            last_error=None,
            stream=iter(chain([first_frame], stream)),
        )

    @abstractmethod
    def _unavailable_probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        raise NotImplementedError

    def _resolve_frame_interval_seconds(self, normalized_source: NormalizedSource) -> float | None:
        return None


class FileSourceAdapter(SourceAdapter):
    source_type = "file"

    def normalize(self, camera: Camera) -> NormalizedSource:
        path = Path(camera.source_uri).expanduser().resolve(strict=False)
        exists = path.exists()
        return NormalizedSource(
            source_type=self.source_type,
            resolved_uri=str(path),
            health_state="healthy" if exists else "missing",
            last_error=None if exists else f"File source does not exist: {path}",
        )

    def exhausted_probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        return SourceProbe(
            health_state="stream_exhausted",
            last_error=f"File replay reached the end of stream: {normalized_source.resolved_uri}",
        )

    def _probe_source(self, normalized_source: NormalizedSource) -> SourceProbe:
        probe = super()._probe_source(normalized_source)
        if probe.stream is None:
            return probe
        return SourceProbe(
            health_state=probe.health_state,
            last_error=probe.last_error,
            stream=probe.stream,
            frame_interval_seconds=self._resolve_frame_interval_seconds(normalized_source),
        )

    def _unavailable_probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        return SourceProbe(
            health_state="source_unavailable",
            last_error=f"File source could not be opened: {normalized_source.resolved_uri}",
        )

    def _resolve_frame_interval_seconds(self, normalized_source: NormalizedSource) -> float | None:
        return _probe_file_frame_interval_seconds(normalized_source.resolved_uri)


class SimulatedEdgeSourceAdapter(SourceAdapter):
    source_type = "simulated_edge"

    def normalize(self, camera: Camera) -> NormalizedSource:
        settings = get_settings()
        root = settings.simulated_edge_root.expanduser().resolve(strict=False)
        requested_path = Path(camera.source_uri.strip())
        path = (root / requested_path).resolve(strict=False)

        try:
            path.relative_to(root)
        except ValueError:
            return NormalizedSource(
                source_type=self.source_type,
                resolved_uri=str(root),
                health_state="invalid_source_path",
                last_error=f"Simulated edge source must stay within {root}: {camera.source_uri}",
            )

        if requested_path.is_absolute():
            return NormalizedSource(
                source_type=self.source_type,
                resolved_uri=str(root),
                health_state="invalid_source_path",
                last_error=f"Simulated edge source must stay within {root}: {camera.source_uri}",
            )

        exists = path.exists()
        return NormalizedSource(
            source_type=self.source_type,
            resolved_uri=str(path),
            health_state="healthy" if exists else "waiting_for_source",
            last_error=None if exists else f"Simulated edge source does not exist: {path}",
        )

    def exhausted_probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        return SourceProbe(
            health_state="stream_exhausted",
            last_error=f"Simulated edge replay reached the end of stream: {normalized_source.resolved_uri}",
        )

    def _probe_source(self, normalized_source: NormalizedSource) -> SourceProbe:
        return SourceProbe(
            health_state="healthy",
            last_error=None,
            stream=self._looping_stream(normalized_source.resolved_uri),
            frame_interval_seconds=self._resolve_frame_interval_seconds(normalized_source),
        )

    @staticmethod
    def _looping_stream(source_uri: str):
        """Yield frames from the video file, looping back to the start at EOF."""
        while True:
            for frame in LazyDataLoader(source_uri):
                yield frame

    def _unavailable_probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        return SourceProbe(
            health_state="source_unavailable",
            last_error=f"Simulated edge source could not be opened: {normalized_source.resolved_uri}",
        )

    def _resolve_frame_interval_seconds(self, normalized_source: NormalizedSource) -> float | None:
        return _probe_file_frame_interval_seconds(normalized_source.resolved_uri)


class RtspSourceAdapter(SourceAdapter):
    source_type = "rtsp"

    def __init__(self) -> None:
        self._probe_lock = Lock()
        self._probe_attempts: dict[str, _ThreadedProbeAttempt] = {}

    def normalize(self, camera: Camera) -> NormalizedSource:
        settings = get_settings()
        resolved_uri = camera.source_uri.strip()
        is_valid = resolved_uri.startswith("rtsp://")
        return NormalizedSource(
            source_type=self.source_type,
            resolved_uri=resolved_uri,
            health_state="healthy" if is_valid else "invalid_rtsp_uri",
            last_error=None if is_valid else f"RTSP source must start with rtsp://: {resolved_uri}",
            connect_timeout_seconds=settings.rtsp_connect_timeout_seconds,
        )

    def probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        if normalized_source.health_state != "healthy":
            return super().probe(normalized_source)

        timeout_seconds = normalized_source.connect_timeout_seconds
        if timeout_seconds is None:
            return self._probe_source(normalized_source)

        probe_attempt = self._get_or_start_probe_attempt(normalized_source)
        probe_attempt.thread.join(timeout=timeout_seconds)
        if probe_attempt.thread.is_alive():
            return self._timeout_probe(normalized_source, timeout_seconds)

        self._clear_probe_attempt(normalized_source.resolved_uri, probe_attempt)
        if probe_attempt.error is not None:
            return SourceProbe(
                health_state="rtsp_unavailable",
                last_error=str(probe_attempt.error),
            )
        if probe_attempt.probe is None:
            return self._unavailable_probe(normalized_source)
        return probe_attempt.probe

    def exhausted_probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        return SourceProbe(
            health_state="rtsp_unavailable",
            last_error=f"RTSP source stopped producing frames: {normalized_source.resolved_uri}",
        )

    def _unavailable_probe(self, normalized_source: NormalizedSource) -> SourceProbe:
        return SourceProbe(
            health_state="rtsp_unavailable",
            last_error=f"RTSP source could not be opened: {normalized_source.resolved_uri}",
        )

    def _get_or_start_probe_attempt(
        self, normalized_source: NormalizedSource
    ) -> _ThreadedProbeAttempt:
        with self._probe_lock:
            existing_attempt = self._probe_attempts.get(normalized_source.resolved_uri)
            if existing_attempt is not None:
                return existing_attempt

            def run_probe() -> None:
                try:
                    probe_attempt.probe = self._probe_source(normalized_source)
                except Exception as error:  # pragma: no cover - defensive path
                    probe_attempt.error = error

            probe_attempt = _ThreadedProbeAttempt(
                thread=Thread(
                    target=run_probe,
                    name=f"citymot-rtsp-probe-{hash(normalized_source.resolved_uri)}",
                    daemon=True,
                )
            )
            self._probe_attempts[normalized_source.resolved_uri] = probe_attempt
            probe_attempt.thread.start()
            return probe_attempt

    def _clear_probe_attempt(
        self,
        resolved_uri: str,
        probe_attempt: _ThreadedProbeAttempt,
        *,
        allow_inflight: bool = False,
    ) -> None:
        with self._probe_lock:
            current_attempt = self._probe_attempts.get(resolved_uri)
            if current_attempt is probe_attempt and (allow_inflight or not probe_attempt.thread.is_alive()):
                self._probe_attempts.pop(resolved_uri, None)

    def _timeout_probe(
        self, normalized_source: NormalizedSource, timeout_seconds: int
    ) -> SourceProbe:
        return SourceProbe(
            health_state="rtsp_unavailable",
            last_error=(
                "RTSP source timed out after "
                f"{timeout_seconds} seconds: {normalized_source.resolved_uri}"
            ),
        )


SOURCE_ADAPTERS: dict[str, SourceAdapter] = {
    "file": FileSourceAdapter(),
    "simulated_edge": SimulatedEdgeSourceAdapter(),
    "rtsp": RtspSourceAdapter(),
}


def _probe_file_frame_interval_seconds(source_uri: str) -> float:
    source_path = Path(source_uri)
    if not source_path.exists() or not source_path.is_file():
        return 1.0 / DEFAULT_FILE_REPLAY_FPS

    try:
        if source_path.stat().st_size < MIN_MEDIA_PROBE_FILE_SIZE_BYTES:
            return 1.0 / DEFAULT_FILE_REPLAY_FPS
    except OSError:
        return 1.0 / DEFAULT_FILE_REPLAY_FPS

    capture = cv2.VideoCapture(source_uri)
    if not capture.isOpened():
        return 1.0 / DEFAULT_FILE_REPLAY_FPS

    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
    finally:
        capture.release()

    if not math.isfinite(fps) or fps <= 0:
        return 1.0 / DEFAULT_FILE_REPLAY_FPS
    return 1.0 / fps


def get_source_adapter(source_type: str) -> SourceAdapter:
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"Unsupported source type: {source_type}")
    return SOURCE_ADAPTERS[source_type]


def normalize_camera_source(camera: Camera) -> NormalizedSource:
    return get_source_adapter(camera.source_type).normalize(camera)


__all__ = [
    "LazyDataLoader",
    "NormalizedSource",
    "SourceAdapter",
    "SourceProbe",
    "get_source_adapter",
    "normalize_camera_source",
]
