from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock

import cv2

from apps.api.results.package import (
    ReplayChannelManifest,
    ReplayDatasetManifest,
    ReplayDatasetManifestError,
    load_replay_dataset_manifest,
    resolve_result_frame_timestamp_ms,
)
from apps.api.results.publisher import ResultIngestPublisher, ResultPublishError
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate


@dataclass(frozen=True)
class ResultRuntimeSnapshot:
    camera_id: int
    dataset_slug: str | None
    replay_state: str
    publisher_active: bool
    latest_batch_sequence: int | None
    latest_frame_timestamp: datetime | None
    last_successful_ingest_at: datetime | None
    latest_duplicate_delivery_count: int
    alignment_warning_count: int
    last_publish_error: str | None


class ReplayDatasetCoordinator:
    def __init__(self) -> None:
        self._lock = Lock()
        self._wall_clock_starts: dict[str, datetime] = {}
        self._refcounts: dict[str, int] = {}

    def acquire_wall_clock_start(self, dataset_slug: str) -> datetime:
        with self._lock:
            current = self._wall_clock_starts.get(dataset_slug)
            if current is None:
                current = datetime.now(UTC)
                self._wall_clock_starts[dataset_slug] = current
                self._refcounts[dataset_slug] = 0
            self._refcounts[dataset_slug] += 1
            return current

    def release(self, dataset_slug: str) -> None:
        with self._lock:
            refcount = self._refcounts.get(dataset_slug)
            if refcount is None:
                return
            if refcount <= 1:
                self._refcounts.pop(dataset_slug, None)
                self._wall_clock_starts.pop(dataset_slug, None)
                return
            self._refcounts[dataset_slug] = refcount - 1


_replay_dataset_coordinator_lock = Lock()
_replay_dataset_coordinator: ReplayDatasetCoordinator | None = None


def get_replay_dataset_coordinator() -> ReplayDatasetCoordinator:
    global _replay_dataset_coordinator
    with _replay_dataset_coordinator_lock:
        if _replay_dataset_coordinator is None:
            _replay_dataset_coordinator = ReplayDatasetCoordinator()
        return _replay_dataset_coordinator


def _empty_snapshot(camera_id: int, *, dataset_slug: str | None = None) -> ResultRuntimeSnapshot:
    return ResultRuntimeSnapshot(
        camera_id=camera_id,
        dataset_slug=dataset_slug,
        replay_state="idle",
        publisher_active=False,
        latest_batch_sequence=None,
        latest_frame_timestamp=None,
        last_successful_ingest_at=None,
        latest_duplicate_delivery_count=0,
        alignment_warning_count=0,
        last_publish_error=None,
    )


class StructuredResultReplayer:
    _MAX_CONSECUTIVE_PUBLISH_FAILURES = 10

    def __init__(
        self,
        *,
        manifest_path: Path,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int,
        batch_size: int,
        replay_tick_seconds: float,
        publisher: ResultIngestPublisher,
        coordinator: ReplayDatasetCoordinator,
    ) -> None:
        self._camera_id = camera_id
        self._camera_slug = camera_slug
        self._stream_session_id = stream_session_id
        self._batch_size = batch_size
        self._replay_tick_seconds = replay_tick_seconds
        self._publisher = publisher
        self._coordinator = coordinator
        self._batch_sequence = 1
        self._cursor = 0
        self._cycle_index = 0
        self._manifest: ReplayDatasetManifest | None = None
        self._channel: ReplayChannelManifest | None = None
        self._frames: tuple[ResultFrameIngest, ...] = ()
        self._cycle_duration_ms = 0
        self._wall_clock_start: datetime | None = None
        self._next_publish_at: datetime | None = None
        self._released = False
        self._consecutive_publish_failures = 0
        self._snapshot = _empty_snapshot(camera_id)

        try:
            self._manifest = load_replay_dataset_manifest(manifest_path)
            self._channel = self._resolve_channel(self._manifest, camera_slug)
            self._frames = self._load_frames(self._channel)
            self._cycle_duration_ms = self._resolve_cycle_duration_ms(self._channel, self._frames)
            self._wall_clock_start = coordinator.acquire_wall_clock_start(self._manifest.dataset_slug)
            self._next_publish_at = self._next_due_at()
            self._snapshot = ResultRuntimeSnapshot(
                camera_id=camera_id,
                dataset_slug=self._manifest.dataset_slug,
                replay_state="idle",
                publisher_active=bool(self._frames),
                latest_batch_sequence=None,
                latest_frame_timestamp=None,
                last_successful_ingest_at=None,
                latest_duplicate_delivery_count=0,
                alignment_warning_count=0,
                last_publish_error=None,
            )
        except ReplayDatasetManifestError as error:
            dataset_slug = self._manifest.dataset_slug if self._manifest is not None else None
            self._snapshot = self._degraded_snapshot(error_message=str(error), dataset_slug=dataset_slug)

    @property
    def snapshot(self) -> ResultRuntimeSnapshot:
        return self._snapshot

    def recording_timestamp_for(self, now: datetime) -> datetime | None:
        if self._manifest is None or self._wall_clock_start is None:
            return None
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        return self._manifest.dataset_start_at + (now - self._wall_clock_start)

    def close(self) -> None:
        self._release_wall_clock_start()

    def publish_due(self, now: datetime) -> ResultRuntimeSnapshot:
        if self._snapshot.replay_state == "degraded":
            return self._snapshot
        if self._manifest is None or self._channel is None or self._wall_clock_start is None:
            return self._snapshot
        if self._next_publish_at is not None and now < self._next_publish_at:
            return self._snapshot
        if not self._frames:
            self._snapshot = ResultRuntimeSnapshot(
                camera_id=self._camera_id,
                dataset_slug=self._manifest.dataset_slug,
                replay_state="completed",
                publisher_active=False,
                latest_batch_sequence=self._snapshot.latest_batch_sequence,
                latest_frame_timestamp=self._snapshot.latest_frame_timestamp,
                last_successful_ingest_at=self._snapshot.last_successful_ingest_at,
                latest_duplicate_delivery_count=self._snapshot.latest_duplicate_delivery_count,
                alignment_warning_count=self._snapshot.alignment_warning_count,
                last_publish_error=self._snapshot.last_publish_error,
            )
            return self._snapshot

        due_frames: list[ResultFrameIngest] = []
        cycle_index = self._cycle_index
        while len(due_frames) < self._batch_size:
            if self._cursor >= len(self._frames):
                if due_frames:
                    break
                self._advance_cycle()
                cycle_index = self._cycle_index
            frame = self._frames[self._cursor]
            due_at = self._due_at(cycle_index, frame)
            if due_at > now:
                break
            due_frames.append(frame)
            self._cursor += 1

        if not due_frames:
            self._next_publish_at = self._next_due_at()
            return self._snapshot

        payload = ResultIngestBatchCreate(
            camera_id=self._camera_id,
            camera_slug=self._camera_slug,
            stream_session_id=self._stream_session_id,
            dataset_slug=self._manifest.dataset_slug,
            dataset_started_at=self._cycle_started_at(cycle_index),
            result_source_type="realtime",
            channel_offset_ms=self._channel.offset_ms,
            batch_sequence=self._batch_sequence,
            frames=due_frames,
        )

        try:
            acknowledgment = self._publisher.publish_batch(payload)
        except ResultPublishError as error:
            self._consecutive_publish_failures += 1
            if self._consecutive_publish_failures >= self._MAX_CONSECUTIVE_PUBLISH_FAILURES:
                self._snapshot = self._degraded_snapshot(
                    error_message=f"permanently degraded after {self._consecutive_publish_failures} consecutive failures: {error}",
                    dataset_slug=self._manifest.dataset_slug,
                )
                self._release_wall_clock_start()
                return self._snapshot
            # Transient failure: keep retrying, don't advance cursor
            backoff_seconds = min(2.0 ** self._consecutive_publish_failures, 30.0)
            self._next_publish_at = datetime.now(UTC) + timedelta(seconds=backoff_seconds)
            self._snapshot = ResultRuntimeSnapshot(
                camera_id=self._camera_id,
                dataset_slug=self._manifest.dataset_slug,
                replay_state="retrying",
                publisher_active=True,
                latest_batch_sequence=self._snapshot.latest_batch_sequence,
                latest_frame_timestamp=self._snapshot.latest_frame_timestamp,
                last_successful_ingest_at=self._snapshot.last_successful_ingest_at,
                latest_duplicate_delivery_count=self._snapshot.latest_duplicate_delivery_count,
                alignment_warning_count=self._snapshot.alignment_warning_count,
                last_publish_error=str(error),
            )
            return self._snapshot

        self._consecutive_publish_failures = 0
        latest_frame_timestamp = self._absolute_frame_timestamp(cycle_index, due_frames[-1])
        self._snapshot = ResultRuntimeSnapshot(
            camera_id=self._camera_id,
            dataset_slug=self._manifest.dataset_slug,
            replay_state="running",
            publisher_active=True,
            latest_batch_sequence=self._batch_sequence,
            latest_frame_timestamp=latest_frame_timestamp,
            last_successful_ingest_at=acknowledgment.last_received_at,
            latest_duplicate_delivery_count=acknowledgment.duplicate_delivery_count,
            alignment_warning_count=acknowledgment.alignment_warning_count,
            last_publish_error=None,
        )
        self._batch_sequence += 1
        self._next_publish_at = self._next_due_at()
        return self._snapshot

    def _degraded_snapshot(
        self,
        *,
        error_message: str,
        dataset_slug: str | None,
    ) -> ResultRuntimeSnapshot:
        return ResultRuntimeSnapshot(
            camera_id=self._camera_id,
            dataset_slug=dataset_slug,
            replay_state="degraded",
            publisher_active=False,
            latest_batch_sequence=self._snapshot.latest_batch_sequence,
            latest_frame_timestamp=self._snapshot.latest_frame_timestamp,
            last_successful_ingest_at=self._snapshot.last_successful_ingest_at,
            latest_duplicate_delivery_count=self._snapshot.latest_duplicate_delivery_count,
            alignment_warning_count=self._snapshot.alignment_warning_count,
            last_publish_error=error_message,
        )

    def _release_wall_clock_start(self) -> None:
        if self._released or self._manifest is None:
            return
        self._coordinator.release(self._manifest.dataset_slug)
        self._released = True

    def _advance_cycle(self) -> None:
        self._cycle_index += 1
        self._cursor = 0

    def _cycle_started_at(self, cycle_index: int) -> datetime:
        assert self._manifest is not None
        return self._manifest.dataset_start_at + timedelta(milliseconds=cycle_index * self._cycle_duration_ms)

    def _absolute_frame_timestamp(self, cycle_index: int, frame: ResultFrameIngest) -> datetime:
        assert self._channel is not None
        return self._cycle_started_at(cycle_index) + timedelta(
            milliseconds=self._channel.offset_ms + frame.frame_timestamp_ms
        )

    def _due_at(self, cycle_index: int, frame: ResultFrameIngest) -> datetime:
        assert self._wall_clock_start is not None
        assert self._channel is not None
        return self._wall_clock_start + timedelta(
            milliseconds=(cycle_index * self._cycle_duration_ms) + self._channel.offset_ms + frame.frame_timestamp_ms
        )

    def _next_due_at(self) -> datetime | None:
        if not self._frames or self._wall_clock_start is None:
            return self._wall_clock_start

        cycle_index = self._cycle_index
        cursor = self._cursor
        if cursor >= len(self._frames):
            cycle_index += 1
            cursor = 0
        return self._due_at(cycle_index, self._frames[cursor])

    def _resolve_cycle_duration_ms(
        self,
        channel: ReplayChannelManifest,
        frames: tuple[ResultFrameIngest, ...],
    ) -> int:
        if not frames:
            return 0

        frame_interval_ms = self._resolve_frame_interval_ms(channel, frames)
        minimum_cycle_duration_ms = max(frames[-1].frame_timestamp_ms + frame_interval_ms, frame_interval_ms, 1)
        video_duration_ms = self._probe_video_duration_ms(channel.video_path)
        if video_duration_ms is None:
            return minimum_cycle_duration_ms
        return max(video_duration_ms, minimum_cycle_duration_ms)

    def _resolve_frame_interval_ms(
        self,
        channel: ReplayChannelManifest,
        frames: tuple[ResultFrameIngest, ...],
    ) -> int:
        positive_deltas = [
            frames[index].frame_timestamp_ms - frames[index - 1].frame_timestamp_ms
            for index in range(1, len(frames))
            if frames[index].frame_timestamp_ms > frames[index - 1].frame_timestamp_ms
        ]
        if positive_deltas:
            return max(min(positive_deltas), 1)
        if channel.fps is not None and channel.fps > 0:
            return max(int(round(1000.0 / channel.fps)), 1)
        return max(int(round(self._replay_tick_seconds * 1000.0)), 1)

    def _probe_video_duration_ms(self, video_path: Path) -> int | None:
        capture = cv2.VideoCapture(str(video_path))
        try:
            if not capture.isOpened():
                return None
            fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        finally:
            capture.release()

        if not math.isfinite(fps) or fps <= 0 or frame_count <= 0:
            return None

        duration_ms = int(round((frame_count / fps) * 1000.0))
        return max(duration_ms, 1)

    def _resolve_channel(
        self,
        manifest: ReplayDatasetManifest,
        camera_slug: str,
    ) -> ReplayChannelManifest:
        channel = manifest.channels_by_camera_slug.get(camera_slug)
        if channel is None:
            raise ReplayDatasetManifestError(
                f"Replay dataset '{manifest.dataset_slug}' has no channel for camera '{camera_slug}'"
            )
        return channel

    def _load_frames(self, channel: ReplayChannelManifest) -> tuple[ResultFrameIngest, ...]:
        try:
            raw_lines = channel.result_path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError as error:
            raise ReplayDatasetManifestError(f"Replay result file not found: {channel.result_path}") from error

        frames: list[ResultFrameIngest] = []
        previous_timestamp_ms: int | None = None
        for line_number, line in enumerate(raw_lines, start=1):
            if not line.strip():
                continue
            try:
                raw_record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ReplayDatasetManifestError(
                    f"Malformed JSONL in {channel.result_path} line {line_number}: {error}"
                ) from error
            if not isinstance(raw_record, dict):
                raise ReplayDatasetManifestError(
                    f"Result record in {channel.result_path} line {line_number} must be an object"
                )
            try:
                frame_timestamp_ms = resolve_result_frame_timestamp_ms(raw_record, channel)
                if previous_timestamp_ms is not None and frame_timestamp_ms < previous_timestamp_ms:
                    raise ReplayDatasetManifestError(
                        f"Out of order frame_timestamp_ms in {channel.result_path} line {line_number}: "
                        f"{frame_timestamp_ms} < {previous_timestamp_ms}"
                    )
                frames.append(
                    ResultFrameIngest(
                        frame_index=int(raw_record["frame_index"]),
                        frame_timestamp_ms=frame_timestamp_ms,
                        detections=list(raw_record.get("detections", [])),
                        tracks=list(raw_record.get("tracks", [])),
                        track_points=list(raw_record.get("track_points", [])),
                        events=list(raw_record.get("events", [])),
                    )
                )
                previous_timestamp_ms = frame_timestamp_ms
            except (KeyError, TypeError, ValueError, ReplayDatasetManifestError) as error:
                raise ReplayDatasetManifestError(
                    f"Invalid result record in {channel.result_path} line {line_number}: {error}"
                ) from error
        return tuple(frames)


__all__ = [
    "ReplayDatasetCoordinator",
    "ResultRuntimeSnapshot",
    "StructuredResultReplayer",
    "get_replay_dataset_coordinator",
]
