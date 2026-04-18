from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Lock, Thread


from apps.api.db.models.devices import Camera, StreamSession
from apps.api.db.session import SessionLocal, get_default_engine
from apps.api.devices.adapters import NormalizedSource, SourceAdapter, SourceProbe
from apps.api.recordings.recorder import RecorderDescriptor, SegmentRecorder
from apps.api.realtime.notifier import publish_realtime_dashboard_refreshes
from apps.api.results.package import ReplayDatasetManifestError, load_replay_dataset_manifest
from apps.api.results.publisher import ResultIngestPublisher, build_result_ingest_publisher
from apps.api.results.runtime import (
    ResultRuntimeSnapshot,
    StructuredResultReplayer,
    get_replay_dataset_coordinator,
)

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class RecordingRuntimeSnapshot:
    camera_id: int
    writer_active: bool
    active_segment_id: int | None
    last_recorder_error: str | None
    latest_finalized_at: datetime | None


@dataclass(frozen=True)
class RuntimeSessionDescriptor:
    camera_id: int
    camera_slug: str
    stream_session_id: int
    stream_session_started_at: datetime
    normalized_source: NormalizedSource
    adapter: SourceAdapter
    reconnect_backoff_seconds: int
    health_poll_interval_seconds: float
    heartbeat_persist_interval_seconds: float
    recordings_root: str
    recording_enabled: bool
    recording_segment_duration_seconds: int
    recording_retention_days: int
    result_manifest_path: str
    result_replay_batch_size: int
    result_replay_tick_seconds: float
    edge_ingest_api_base_url: str
    edge_ingest_token: str
    database_url: str


class _SessionWorker:
    def __init__(self, descriptor: RuntimeSessionDescriptor) -> None:
        self.descriptor = descriptor
        self._stop_event = Event()
        self._initial_state_ready = Event()
        self._thread = Thread(
            target=self._run,
            name=f"citymot-ingest-{descriptor.camera_id}",
            daemon=True,
        )
        self._result_thread: Thread | None = None
        self._reconnect_attempts = 0
        self._last_error: str | None = None
        # Share the process-wide engine; per-worker engines would multiply
        # connection pool usage by N cameras and exhaust pg_stat_activity.
        self._engine = get_default_engine()
        self._session_factory = SessionLocal
        self._recording_snapshot = RecordingRuntimeSnapshot(
            camera_id=descriptor.camera_id,
            writer_active=False,
            active_segment_id=None,
            last_recorder_error=None,
            latest_finalized_at=None,
        )
        self._recorder = SegmentRecorder(
            RecorderDescriptor(
                camera_id=descriptor.camera_id,
                camera_slug=descriptor.camera_slug,
                stream_session_id=descriptor.stream_session_id,
                source_type=descriptor.normalized_source.source_type,
                recordings_root=Path(descriptor.recordings_root),
                segment_duration_seconds=descriptor.recording_segment_duration_seconds,
                retention_days=descriptor.recording_retention_days,
                database_url=descriptor.database_url,
                enabled=descriptor.recording_enabled,
            )
        )
        self._result_publisher: ResultIngestPublisher | None = None
        self._result_replayer: StructuredResultReplayer | None = None
        self._result_snapshot: ResultRuntimeSnapshot | None = None
        self._last_running_heartbeat_at: datetime | None = None
        if self._should_enable_result_replay():
            self._result_publisher = build_result_ingest_publisher(
                api_base_url=descriptor.edge_ingest_api_base_url,
                edge_ingest_token=descriptor.edge_ingest_token,
                session_factory=self._session_factory,
            )
            self._result_replayer = StructuredResultReplayer(
                manifest_path=Path(descriptor.result_manifest_path),
                camera_id=descriptor.camera_id,
                camera_slug=descriptor.camera_slug,
                stream_session_id=descriptor.stream_session_id,
                batch_size=descriptor.result_replay_batch_size,
                replay_tick_seconds=descriptor.result_replay_tick_seconds,
                publisher=self._result_publisher,
                coordinator=get_replay_dataset_coordinator(),
            )
            self._result_snapshot = self._result_replayer.snapshot
            self._result_thread = Thread(
                target=self._run_result_loop,
                name=f"citymot-replay-{descriptor.camera_id}",
                daemon=True,
            )

    def _should_enable_result_replay(self) -> bool:
        source_type = self.descriptor.normalized_source.source_type
        if source_type == "simulated_edge":
            return True
        if source_type != "file":
            return False

        try:
            manifest = load_replay_dataset_manifest(Path(self.descriptor.result_manifest_path))
        except ReplayDatasetManifestError:
            return False

        channel = manifest.channels_by_camera_slug.get(self.descriptor.camera_slug)
        return channel is not None and channel.result_path.exists()

    def start(self) -> None:
        if self._result_replayer is not None:
            self._recorder.prepare_for_capture(
                self._recording_timestamp_for(self.descriptor.stream_session_started_at)
            )
            self._set_recording_snapshot(last_recorder_error=None)
        self._thread.start()
        if self._result_thread is not None:
            self._result_thread.start()

    def await_initial_state(self, timeout_seconds: float = 30.0) -> None:
        if not self._initial_state_ready.wait(timeout=timeout_seconds):
            raise TimeoutError(
                f"Timed out waiting for runtime session {self.descriptor.stream_session_id} to start"
            )

    def stop(self) -> None:
        self._stop_event.set()
        self._thread.join(timeout=5.0)
        if self._result_thread is not None:
            self._result_thread.join(timeout=5.0)

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def recording_snapshot(self) -> RecordingRuntimeSnapshot:
        return self._recording_snapshot

    def result_snapshot(self) -> ResultRuntimeSnapshot | None:
        return self._result_snapshot

    def replay_recording_timestamp_for(self, now: datetime) -> datetime | None:
        if self._result_replayer is None:
            return None
        return self._result_replayer.recording_timestamp_for(now)

    def _persist_runtime_state(
        self,
        *,
        status: str,
        health_state: str,
        last_error: str | None,
        last_heartbeat_at: datetime,
        stopped_at: datetime | None = None,
    ) -> None:
        self._last_error = last_error

        with self._session_factory() as session:
            stream_session = session.get(StreamSession, self.descriptor.stream_session_id)
            camera = session.get(Camera, self.descriptor.camera_id)
            if stream_session is None or camera is None:
                return

            should_publish_dashboard_refresh = (
                stream_session.status != status
                or stream_session.health_state != health_state
                or stream_session.last_error != last_error
                or stream_session.stopped_at != stopped_at
                or camera.status != status
                or camera.last_error != last_error
            )

            stream_session.status = status
            stream_session.health_state = health_state
            stream_session.reconnect_attempts = self._reconnect_attempts
            stream_session.last_error = last_error
            stream_session.last_heartbeat_at = last_heartbeat_at
            if stopped_at is not None:
                stream_session.stopped_at = stopped_at

            camera.status = status
            camera.last_error = last_error
            session.add_all([stream_session, camera])
            session.commit()
        if should_publish_dashboard_refresh:
            try:
                publish_realtime_dashboard_refreshes(self.descriptor.camera_id)
            except Exception:
                LOGGER.exception(
                    "Failed to publish realtime dashboard refresh for camera %s stream session %s",
                    self.descriptor.camera_id,
                    self.descriptor.stream_session_id,
                )
        if status == "running" and health_state == "healthy" and last_error is None:
            self._last_running_heartbeat_at = last_heartbeat_at
        else:
            self._last_running_heartbeat_at = None

    def _mark_initial_state_ready(self) -> None:
        if not self._initial_state_ready.is_set():
            self._initial_state_ready.set()

    def _running_heartbeat_interval(self) -> timedelta:
        # Persist "running" heartbeats at most once every N seconds so 14
        # cameras do not generate ~28 UPDATE statements per second against
        # stream_sessions + cameras. Status / health / error transitions bypass
        # this throttle (they flow through _persist_runtime_state immediately).
        return timedelta(
            seconds=max(self.descriptor.heartbeat_persist_interval_seconds, 0.05)
        )

    def _should_persist_running_heartbeat(self, heartbeat_at: datetime) -> bool:
        if self._last_running_heartbeat_at is None:
            return True
        return heartbeat_at - self._last_running_heartbeat_at >= self._running_heartbeat_interval()

    def _recording_timestamp_for(self, now: datetime) -> datetime:
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        if self._result_replayer is None:
            return now
        return self._result_replayer.recording_timestamp_for(now) or now

    def _wait_for_next_frame(
        self,
        *,
        frame_interval_seconds: float | None,
        next_frame_due_monotonic: float | None,
    ) -> tuple[float | None, bool]:
        if frame_interval_seconds is None or frame_interval_seconds <= 0:
            return next_frame_due_monotonic, self._stop_event.is_set()

        now = time.monotonic()
        if next_frame_due_monotonic is None:
            next_frame_due_monotonic = now
        next_frame_due_monotonic = max(next_frame_due_monotonic + frame_interval_seconds, now)
        remaining = next_frame_due_monotonic - now
        if remaining > 0 and self._stop_event.wait(timeout=remaining):
            return next_frame_due_monotonic, True
        return next_frame_due_monotonic, False

    def _set_recording_snapshot(self, *, last_recorder_error: str | None) -> None:
        self._recording_snapshot = RecordingRuntimeSnapshot(
            camera_id=self.descriptor.camera_id,
            writer_active=self._recorder.is_open(),
            active_segment_id=self._recorder.current_segment_id,
            last_recorder_error=last_recorder_error,
            latest_finalized_at=self._recorder.latest_finalized_at,
        )

    def _publish_due_results(self, now: datetime) -> None:
        if self._result_replayer is None:
            return
        try:
            self._result_snapshot = self._result_replayer.publish_due(now)
        except Exception as error:  # pragma: no cover - defensive path
            LOGGER.exception(
                "Camera %s stream session %s result replay failed unexpectedly",
                self.descriptor.camera_id,
                self.descriptor.stream_session_id,
            )
            previous = self._result_snapshot
            self._result_snapshot = ResultRuntimeSnapshot(
                camera_id=self.descriptor.camera_id,
                dataset_slug=None if previous is None else previous.dataset_slug,
                replay_state="degraded",
                publisher_active=False,
                latest_batch_sequence=None if previous is None else previous.latest_batch_sequence,
                latest_frame_timestamp=None if previous is None else previous.latest_frame_timestamp,
                last_successful_ingest_at=None if previous is None else previous.last_successful_ingest_at,
                latest_duplicate_delivery_count=0 if previous is None else previous.latest_duplicate_delivery_count,
                alignment_warning_count=0 if previous is None else previous.alignment_warning_count,
                last_publish_error=str(error),
            )

    def _run_result_loop(self) -> None:
        while not self._stop_event.is_set():
            self._publish_due_results(datetime.now(UTC))
            if self._result_snapshot is not None and self._result_snapshot.replay_state in {
                "completed",
                "degraded",
            }:
                # "degraded" means permanently degraded (max retries exhausted).
                # "retrying" is transient and should continue the loop.
                return
            tick = self.descriptor.result_replay_tick_seconds
            if self._result_snapshot is not None and self._result_snapshot.replay_state == "retrying":
                # Use longer tick while retrying to avoid busy-waiting
                tick = max(tick, 2.0)
            if self._stop_event.wait(timeout=tick):
                return

    def _retry_delay_seconds(self) -> float:
        return float(self.descriptor.reconnect_backoff_seconds)

    def _merge_error_messages(self, *parts: str | None) -> str | None:
        messages: list[str] = []
        for part in parts:
            if part is None:
                continue
            normalized = part.strip()
            if normalized and normalized not in messages:
                messages.append(normalized)
        return "; ".join(messages) if messages else None

    def _finalize_recorder(
        self,
        *,
        status: str,
        integrity_flag: str,
        last_error: str | None,
        finished_at: datetime | None = None,
    ) -> str | None:
        try:
            self._recorder.finalize(
                status=status,
                integrity_flag=integrity_flag,
                finished_at=finished_at,
                last_error=last_error,
            )
            return last_error
        except Exception as error:  # pragma: no cover - defensive path
            LOGGER.exception(
                "Camera %s stream session %s failed to finalize recording output",
                self.descriptor.camera_id,
                self.descriptor.stream_session_id,
            )
            return self._merge_error_messages(last_error, f"recorder finalize failed: {error}")

    def _finalize_open_segment_for_interruption(
        self,
        *,
        last_error: str | None,
        finished_at: datetime | None = None,
    ) -> str | None:
        if not self._recorder.is_open():
            self._set_recording_snapshot(last_recorder_error=last_error)
            return last_error

        recorder_error = self._finalize_recorder(
            status="partial" if self._recorder.has_frames() else "failed",
            integrity_flag="truncated" if self._recorder.has_frames() else "missing_file",
            last_error=last_error,
            finished_at=finished_at,
        )
        self._set_recording_snapshot(last_recorder_error=recorder_error)
        return recorder_error

    def _persist_probe(self, probe: SourceProbe, *, status: str) -> None:
        if status == "degraded" and probe.last_error is not None:
            LOGGER.warning(
                "Camera %s stream session %s degraded: %s",
                self.descriptor.camera_id,
                self.descriptor.stream_session_id,
                probe.last_error,
            )

        self._persist_runtime_state(
            status=status,
            health_state=probe.health_state,
            last_error=probe.last_error,
            last_heartbeat_at=datetime.now(UTC),
        )
        if status == "running" and probe.stream is not None:
            if self.descriptor.normalized_source.source_type == "simulated_edge":
                self._mark_initial_state_ready()
            return
        self._mark_initial_state_ready()

    def _run(self) -> None:
        active_stream = None
        active_frame_interval_seconds: float | None = None
        next_frame_due_monotonic: float | None = None

        try:
            while not self._stop_event.is_set():
                if active_stream is None:
                    probe = self.descriptor.adapter.probe(self.descriptor.normalized_source)
                    if probe.stream is None:
                        self._reconnect_attempts += 1
                        self._persist_probe(probe, status="degraded")
                        if self._stop_event.wait(timeout=self._retry_delay_seconds()):
                            break
                        continue

                    active_stream = iter(probe.stream)
                    active_frame_interval_seconds = probe.frame_interval_seconds
                    next_frame_due_monotonic = time.monotonic()
                    if self._result_replayer is not None:
                        self._recorder.prepare_for_capture(self._recording_timestamp_for(datetime.now(UTC)))
                        self._set_recording_snapshot(last_recorder_error=None)
                    self._persist_probe(probe, status="running")
                    continue

                try:
                    frame = next(active_stream)
                except StopIteration:
                    active_stream = None
                    active_frame_interval_seconds = None
                    next_frame_due_monotonic = None
                    self._reconnect_attempts += 1
                    exhausted_probe = self.descriptor.adapter.exhausted_probe(self.descriptor.normalized_source)
                    finished_at = self._recording_timestamp_for(datetime.now(UTC))
                    recorder_error = self._finalize_open_segment_for_interruption(
                        last_error=exhausted_probe.last_error,
                        finished_at=finished_at,
                    )
                    self._persist_runtime_state(
                        status="degraded",
                        health_state=exhausted_probe.health_state,
                        last_error=recorder_error,
                        last_heartbeat_at=datetime.now(UTC),
                    )
                    self._mark_initial_state_ready()
                    if self._stop_event.wait(timeout=self._retry_delay_seconds()):
                        break
                    continue
                except OSError as error:
                    active_stream = None
                    active_frame_interval_seconds = None
                    next_frame_due_monotonic = None
                    self._reconnect_attempts += 1
                    finished_at = self._recording_timestamp_for(datetime.now(UTC))
                    recorder_error = self._finalize_recorder(
                        status="failed",
                        integrity_flag="corrupt",
                        last_error=str(error),
                        finished_at=finished_at,
                    )
                    self._set_recording_snapshot(last_recorder_error=recorder_error)
                    self._persist_runtime_state(
                        status="degraded",
                        health_state="degraded",
                        last_error=recorder_error,
                        last_heartbeat_at=datetime.now(UTC),
                    )
                    self._mark_initial_state_ready()
                    if self._stop_event.wait(timeout=self._retry_delay_seconds()):
                        break
                    continue
                except Exception as error:  # pragma: no cover - defensive path
                    active_stream = None
                    active_frame_interval_seconds = None
                    next_frame_due_monotonic = None
                    self._reconnect_attempts += 1
                    LOGGER.exception(
                        "Camera %s stream session %s hit an unexpected runtime error",
                        self.descriptor.camera_id,
                        self.descriptor.stream_session_id,
                    )
                    finished_at = self._recording_timestamp_for(datetime.now(UTC))
                    recorder_error = self._finalize_open_segment_for_interruption(
                        last_error=str(error),
                        finished_at=finished_at,
                    )
                    self._persist_runtime_state(
                        status="degraded",
                        health_state="source_unavailable",
                        last_error=recorder_error,
                        last_heartbeat_at=datetime.now(UTC),
                    )
                    self._mark_initial_state_ready()
                    if self._stop_event.wait(timeout=self._retry_delay_seconds()):
                        break
                    continue

                try:
                    captured_at = self._recording_timestamp_for(datetime.now(UTC))
                    self._recorder.append_frame(frame, captured_at=captured_at)
                    self._set_recording_snapshot(last_recorder_error=None)
                except OSError as error:
                    finished_at = self._recording_timestamp_for(datetime.now(UTC))
                    recorder_error = self._finalize_recorder(
                        status="failed",
                        integrity_flag="corrupt",
                        last_error=str(error),
                        finished_at=finished_at,
                    )
                    self._set_recording_snapshot(last_recorder_error=recorder_error)
                    self._persist_runtime_state(
                        status="degraded",
                        health_state="degraded",
                        last_error=recorder_error,
                        last_heartbeat_at=datetime.now(UTC),
                    )
                    self._mark_initial_state_ready()
                    if self._stop_event.wait(timeout=self._retry_delay_seconds()):
                        break
                    continue
                except Exception as error:  # pragma: no cover - defensive path
                    LOGGER.exception(
                        "Camera %s stream session %s recorder failed while processing a frame",
                        self.descriptor.camera_id,
                        self.descriptor.stream_session_id,
                    )
                    finished_at = self._recording_timestamp_for(datetime.now(UTC))
                    recorder_error = self._finalize_open_segment_for_interruption(
                        last_error=str(error),
                        finished_at=finished_at,
                    )
                    self._persist_runtime_state(
                        status="degraded",
                        health_state="degraded",
                        last_error=recorder_error,
                        last_heartbeat_at=datetime.now(UTC),
                    )
                    self._mark_initial_state_ready()
                    if self._stop_event.wait(timeout=self._retry_delay_seconds()):
                        break
                    continue

                heartbeat_at = datetime.now(UTC)
                if self._should_persist_running_heartbeat(heartbeat_at):
                    self._persist_runtime_state(
                        status="running",
                        health_state="healthy",
                        last_error=None,
                        last_heartbeat_at=heartbeat_at,
                    )
                self._mark_initial_state_ready()
                next_frame_due_monotonic, should_stop = self._wait_for_next_frame(
                    frame_interval_seconds=active_frame_interval_seconds,
                    next_frame_due_monotonic=next_frame_due_monotonic,
                )
                if should_stop:
                    break
        finally:
            finished_at = self._recording_timestamp_for(datetime.now(UTC))
            recorder_error = self._finalize_recorder(
                status="partial" if self._recorder.has_frames() else "failed",
                integrity_flag="truncated" if self._recorder.has_frames() else "missing_file",
                last_error=self._last_error,
                finished_at=finished_at,
            )
            self._set_recording_snapshot(last_recorder_error=recorder_error)
            now = datetime.now(UTC)
            self._persist_runtime_state(
                status="stopped",
                health_state="stopped",
                last_error=recorder_error,
                last_heartbeat_at=now,
                stopped_at=now,
            )
            self._mark_initial_state_ready()
            if self._result_replayer is not None:
                self._result_replayer.close()
            if self._result_publisher is not None:
                self._result_publisher.close()
            # Engine is shared across workers; do not dispose.


class IngestionRuntimeManager:
    def __init__(self) -> None:
        self._lock = Lock()
        self._workers: dict[int, _SessionWorker] = {}

    def start_session(self, descriptor: RuntimeSessionDescriptor) -> None:
        with self._lock:
            existing_worker = self._workers.get(descriptor.camera_id)
            if existing_worker is not None:
                existing_worker.stop()
            worker = _SessionWorker(descriptor)
            self._workers[descriptor.camera_id] = worker
            worker.start()

        worker.await_initial_state()

    def stop_session(self, camera_id: int) -> None:
        with self._lock:
            worker = self._workers.pop(camera_id, None)
        if worker is not None:
            worker.stop()

    def has_active_session(self, camera_id: int) -> bool:
        with self._lock:
            worker = self._workers.get(camera_id)
            if worker is None:
                return False
            if not worker.is_alive():
                self._workers.pop(camera_id, None)
                return False
            return True

    def get_recording_snapshot(self, camera_id: int) -> RecordingRuntimeSnapshot | None:
        with self._lock:
            worker = self._workers.get(camera_id)
            return None if worker is None else worker.recording_snapshot()

    def get_result_snapshot(self, camera_id: int) -> ResultRuntimeSnapshot | None:
        with self._lock:
            worker = self._workers.get(camera_id)
            return None if worker is None else worker.result_snapshot()

    def translate_wall_clock_to_recording_timestamp(
        self,
        camera_id: int,
        at: datetime,
    ) -> datetime | None:
        with self._lock:
            worker = self._workers.get(camera_id)
            return None if worker is None else worker.replay_recording_timestamp_for(at)

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()

        for worker in workers:
            worker.stop()


_runtime_manager_lock = Lock()
_runtime_manager: IngestionRuntimeManager | None = None


def get_ingestion_runtime_manager() -> IngestionRuntimeManager:
    global _runtime_manager
    with _runtime_manager_lock:
        if _runtime_manager is None:
            _runtime_manager = IngestionRuntimeManager()
        return _runtime_manager


def reset_ingestion_runtime_manager() -> IngestionRuntimeManager:
    global _runtime_manager
    with _runtime_manager_lock:
        if _runtime_manager is not None:
            _runtime_manager.stop_all()
        _runtime_manager = IngestionRuntimeManager()
        return _runtime_manager


__all__ = [
    "IngestionRuntimeManager",
    "RecordingRuntimeSnapshot",
    "RuntimeSessionDescriptor",
    "get_ingestion_runtime_manager",
    "reset_ingestion_runtime_manager",
]
