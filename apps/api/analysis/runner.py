from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import math
from pathlib import Path
import shutil
import subprocess  # noqa: F401  # for CalledProcessError caught below
import tempfile
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models import RecordingSegment
from apps.api.history.provider import get_history_media_provider
from apps.api.media.live_session_provider import get_live_session_media_provider
from apps.api.platform.subprocess import run_bounded
from apps.api.platform_contract import PHASE_ONE_TRACKING_BASELINE
from apps.api.settings import get_settings


@dataclass(frozen=True)
class ReanalysisFrameRecord:
    frame_index: int
    frame_timestamp_ms: int
    detections: list[dict[str, object]]
    tracks: list[dict[str, object]]
    track_points: list[dict[str, object]]
    events: list[dict[str, object]]


@dataclass(frozen=True)
class ReanalysisBatch:
    camera_id: int
    camera_slug: str
    stream_session_id: int
    dataset_slug: str
    dataset_started_at: datetime
    batch_sequence: int
    frames: list[ReanalysisFrameRecord]


class OfflineReanalysisRunnerError(RuntimeError):
    def __init__(self, failure_stage: str, message: str) -> None:
        super().__init__(message)
        self.failure_stage = failure_stage


class RunnerPreparationError(OfflineReanalysisRunnerError):
    def __init__(self, message: str) -> None:
        super().__init__("runner_preparation", message)


class TrackerExecutionError(OfflineReanalysisRunnerError):
    def __init__(self, message: str) -> None:
        super().__init__("tracker_execution", message)


_SUBPROCESS_STREAM_PREVIEW_CHARS = 600


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


AVAILABLE_TRACKERS: dict[str, dict[str, str]] = {
    "bytetrack": {
        "label": "ByteTrack",
        "tracker": "bytetrack",
        "config": "boxmot/configs/trackers/bytetrack_dual_tuned.yaml",
    },
    "botsort": {
        "label": "BoT-SORT",
        "tracker": "botsort",
        "config": "boxmot/configs/trackers/botsort.yaml",
    },
    "ocsort": {
        "label": "OC-SORT",
        "tracker": "ocsort",
        "config": "boxmot/configs/trackers/ocsort.yaml",
    },
    "deepocsort": {
        "label": "Deep OC-SORT",
        "tracker": "deepocsort",
        "config": "boxmot/configs/trackers/deepocsort.yaml",
    },
    "strongsort": {
        "label": "StrongSORT",
        "tracker": "strongsort",
        "config": "boxmot/configs/trackers/strongsort.yaml",
    },
    "hybridsort": {
        "label": "HybridSORT",
        "tracker": "hybridsort",
        "config": "boxmot/configs/trackers/hybridsort.yaml",
    },
    "boosttrack": {
        "label": "BoostTrack",
        "tracker": "boosttrack",
        "config": "boxmot/configs/trackers/boosttrack.yaml",
    },
}


def _resolve_tracker_config_path(tracker_type: str | None = None) -> tuple[str, Path]:
    # When the caller does not override the tracker, honor the frozen platform
    # baseline contract (``PHASE_ONE_TRACKING_BASELINE``) rather than silently
    # hardcoding "bytetrack". That keeps the baseline dict the single source of
    # truth for detector / reid / tracker / tracker_config, so the job command
    # line stays in sync with what's documented in platform_contract.py.
    if tracker_type is None:
        baseline_tracker = str(PHASE_ONE_TRACKING_BASELINE["tracker"])
        baseline_config = str(PHASE_ONE_TRACKING_BASELINE["tracker_config"])
        config_path = (_repo_root() / baseline_config).resolve()
        if not config_path.exists():
            raise RunnerPreparationError(f"Tracker config does not exist: {config_path}")
        return baseline_tracker, config_path

    tracker_info = AVAILABLE_TRACKERS.get(tracker_type)
    if tracker_info is None:
        raise RunnerPreparationError(f"Unknown tracker type: {tracker_type}")
    config_path = (_repo_root() / tracker_info["config"]).resolve()
    if not config_path.exists():
        raise RunnerPreparationError(f"Tracker config does not exist: {config_path}")
    return tracker_info["tracker"], config_path


def _probe_frame_timestamps_ms(*, playlist_path: Path) -> list[int]:
    try:
        completed = run_bounded(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "frame=best_effort_timestamp_time",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(playlist_path),
            ],
            kind="ffprobe",
            check=True,
        )
    except subprocess.CalledProcessError as error:
        raise RunnerPreparationError(_format_subprocess_failure("ffprobe", error)) from error

    raw_timestamps: list[float] = []
    for line in completed.stdout.splitlines():
        stripped = line.strip()
        if not stripped or stripped == "N/A":
            continue
        try:
            raw_timestamps.append(float(stripped))
        except ValueError as error:
            raise RunnerPreparationError(
                f"ffprobe emitted an invalid frame timestamp value: {stripped}"
            ) from error

    if not raw_timestamps:
        raise RunnerPreparationError("ffprobe did not report any frame timestamps for the history media window")

    first_timestamp = raw_timestamps[0]
    return [max(int(round((timestamp - first_timestamp) * 1000.0)), 0) for timestamp in raw_timestamps]


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _resolve_recording_frame_timestamps_ms(
    *,
    db: Session,
    camera_id: int,
    stream_session_id: int | None,
    window_start: datetime,
    window_end: datetime,
) -> list[int]:
    normalized_window_start = _normalize_utc(window_start)
    normalized_window_end = _normalize_utc(window_end)

    statement = (
        select(RecordingSegment)
        .where(
            RecordingSegment.camera_id == camera_id,
            RecordingSegment.status == "finalized",
            RecordingSegment.integrity_flag == "ok",
            RecordingSegment.frame_count > 0,
            RecordingSegment.start_timestamp < normalized_window_end,
            RecordingSegment.end_timestamp > normalized_window_start,
        )
        .order_by(
            RecordingSegment.start_timestamp.asc(),
            RecordingSegment.segment_index.asc(),
            RecordingSegment.id.asc(),
        )
    )
    if stream_session_id is not None:
        statement = statement.where(RecordingSegment.stream_session_id == stream_session_id)

    frame_timestamps_ms: list[int] = []
    for segment in db.scalars(statement).all():
        segment_start = _normalize_utc(segment.start_timestamp)
        segment_end = _normalize_utc(segment.end_timestamp)
        overlap_start = max(segment_start, normalized_window_start)
        overlap_end = min(segment_end, normalized_window_end)
        if overlap_start >= overlap_end:
            continue

        fps = max(float(segment.fps), 1e-6)
        frame_count = max(int(segment.frame_count), 1)
        start_frame = min(
            max(int(math.ceil((overlap_start - segment_start).total_seconds() * fps)), 0),
            frame_count,
        )
        end_frame = min(
            max(int(math.ceil((overlap_end - segment_start).total_seconds() * fps)), 0),
            frame_count,
        )
        if end_frame <= start_frame:
            end_frame = min(start_frame + 1, frame_count)

        for frame_index in range(start_frame, end_frame):
            frame_started_at = segment_start + timedelta(seconds=frame_index / fps)
            frame_timestamps_ms.append(
                max(int(round((frame_started_at - normalized_window_start).total_seconds() * 1000.0)), 0)
            )

    return frame_timestamps_ms


def _resolve_effective_covered_media_start(
    *,
    db: Session,
    camera_id: int,
    stream_session_id: int | None,
    window_start: datetime,
    window_end: datetime,
) -> datetime:
    normalized_window_start = _normalize_utc(window_start)
    normalized_window_end = _normalize_utc(window_end)

    statement = (
        select(RecordingSegment)
        .where(
            RecordingSegment.camera_id == camera_id,
            RecordingSegment.status == "finalized",
            RecordingSegment.integrity_flag == "ok",
            RecordingSegment.frame_count > 0,
            RecordingSegment.start_timestamp < normalized_window_end,
            RecordingSegment.end_timestamp > normalized_window_start,
        )
        .order_by(
            RecordingSegment.start_timestamp.asc(),
            RecordingSegment.segment_index.asc(),
            RecordingSegment.id.asc(),
        )
    )
    if stream_session_id is not None:
        statement = statement.where(RecordingSegment.stream_session_id == stream_session_id)

    earliest_frame_start: datetime | None = None
    for segment in db.scalars(statement).all():
        segment_start = _normalize_utc(segment.start_timestamp)
        segment_end = _normalize_utc(segment.end_timestamp)
        overlap_start = max(segment_start, normalized_window_start)
        overlap_end = min(segment_end, normalized_window_end)
        if overlap_start >= overlap_end:
            continue

        fps = max(float(segment.fps), 1e-6)
        frame_count = max(int(segment.frame_count), 1)
        first_frame_index = min(
            max(int(math.ceil((overlap_start - segment_start).total_seconds() * fps)), 0),
            frame_count - 1,
        )
        first_frame_start = segment_start + timedelta(seconds=first_frame_index / fps)
        if earliest_frame_start is None or first_frame_start < earliest_frame_start:
            earliest_frame_start = first_frame_start

    return normalized_window_start if earliest_frame_start is None else max(earliest_frame_start, normalized_window_start)


def _stream_preview(label: str, value: object | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    stripped = value.strip()
    if not stripped:
        return None
    if len(stripped) <= _SUBPROCESS_STREAM_PREVIEW_CHARS:
        return f"{label}: {stripped}"
    preview = stripped[:_SUBPROCESS_STREAM_PREVIEW_CHARS]
    truncated_chars = len(stripped) - _SUBPROCESS_STREAM_PREVIEW_CHARS
    return f"{label}: {preview}... [truncated {truncated_chars} chars]"


def _format_subprocess_failure(command_name: str, error: subprocess.CalledProcessError) -> str:
    details = [f"{command_name} failed with exit code {error.returncode}"]
    stdout_value = getattr(error, "stdout", None)
    if stdout_value is None:
        stdout_value = getattr(error, "output", None)
    stdout_preview = _stream_preview("stdout", stdout_value)
    stderr_preview = _stream_preview("stderr", getattr(error, "stderr", None))
    if stdout_preview is not None:
        details.append(stdout_preview)
    if stderr_preview is not None:
        details.append(stderr_preview)
    return "; ".join(details)


def _analysis_workspace_root(
    *,
    target_result_version_id: int,
    camera_id: int,
    analysis_job_run_id: int | None,
) -> Path:
    camera_root = get_settings().analysis_jobs_root / str(target_result_version_id) / str(camera_id)
    if analysis_job_run_id is None:
        run_token = f"adhoc-{uuid4().hex}"
    else:
        run_token = f"run-{analysis_job_run_id}"
    workspace_root = camera_root / run_token
    if workspace_root.exists():
        workspace_root = camera_root / f"{run_token}-{uuid4().hex[:8]}"
    return workspace_root


def _cleanup_analysis_workspace(*, frames_root: Path, analysis_root: Path) -> None:
    shutil.rmtree(frames_root, ignore_errors=True)
    with contextlib.suppress(OSError):
        analysis_root.rmdir()


def _tracks_by_frame_from_labels(
    *,
    labels_root: Path,
    camera_id: int,
    frame_count: int,
) -> dict[int, list[dict[str, object]]]:
    if labels_root.exists() and not labels_root.is_dir():
        raise TrackerExecutionError(f"Unexpected BoxMOT labels path (not a directory): {labels_root}")

    txt_files = sorted(labels_root.glob("*.txt")) if labels_root.exists() else []
    if labels_root.exists() and not txt_files and any(labels_root.iterdir()):
        raise TrackerExecutionError(f"BoxMOT labels directory contained no parseable .txt files: {labels_root}")

    tracks_by_frame: dict[int, list[dict[str, object]]] = {}
    if not txt_files:
        return tracks_by_frame

    try:
        for txt_file in txt_files:
            with txt_file.open("r", encoding="utf-8") as handle:
                for line_number, raw_line in enumerate(handle, start=1):
                    line = raw_line.strip()
                    if not line:
                        continue
                    values = line.split(",")
                    if len(values) < 8:
                        raise TrackerExecutionError(
                            f"Malformed BoxMOT label line in {txt_file.name}:{line_number}: {line}"
                        )
                    frame_token, track_token, x, y, w, h, _not_ignored, class_token, *_rest = values
                    frame_number = int(frame_token)
                    if frame_number < 1 or frame_number > frame_count:
                        raise TrackerExecutionError(
                            f"BoxMOT tracking emitted out-of-range frame {frame_number} for camera {camera_id}"
                        )
                    # BoxMOT writes 1-indexed classes; convert back to 0-indexed.
                    mot_class = int(class_token)
                    class_id = max(mot_class - 1, 0)
                    # Confidence is the 9th column (index 8); fall back to 1.0
                    # if the line has only 8 columns.
                    score = float(_rest[0]) if _rest else 1.0
                    tracks_by_frame.setdefault(frame_number, []).append(
                        {
                            "track_id": int(track_token),
                            "bbox": [
                                float(x),
                                float(y),
                                float(x) + float(w),
                                float(y) + float(h),
                            ],
                            "score": score,
                            "class_id": class_id,
                        }
                    )
    except TrackerExecutionError:
        raise
    except Exception as error:
        raise TrackerExecutionError(
            f"Failed to parse BoxMOT tracking output for camera {camera_id}: {error}"
        ) from error
    return tracks_by_frame


def _run_boxmot_tracking(
    *,
    camera_id: int,
    frames_root: Path,
    tracker_name: str,
    tracker_config_path: Path,
) -> dict[int, list[dict[str, object]]]:
    baseline = dict(PHASE_ONE_TRACKING_BASELINE)
    with tempfile.TemporaryDirectory(prefix=f"phase8-offline-reanalysis-{camera_id}-") as run_root:
        try:
            run_bounded(
                [
                    "uv",
                    "run",
                    "python",
                    "-m",
                    "boxmot.engine.cli",
                    "track",
                    str(baseline["detector"]),
                    str(baseline["reid"]),
                    tracker_name,
                    "--source",
                    str(frames_root),
                    "--project",
                    run_root,
                    "--name",
                    "offline-reanalysis",
                    "--exist-ok",
                    "--save-txt",
                    "--device",
                    "cpu",
                    "--tracker-config",
                    str(tracker_config_path),
                ],
                kind="boxmot",
                check=True,
            )
        except subprocess.CalledProcessError as error:
            raise TrackerExecutionError(_format_subprocess_failure("BoxMOT tracking", error)) from error

        labels_root = Path(run_root) / "offline-reanalysis" / "labels"
        extracted_frame_paths = sorted(frames_root.glob("*.jpg"))
        return _tracks_by_frame_from_labels(
            labels_root=labels_root,
            camera_id=camera_id,
            frame_count=len(extracted_frame_paths),
        )


def _frames_from_playlist(
    *,
    playlist_path: Path,
    camera_id: int,
    target_result_version_id: int,
    analysis_job_run_id: int | None,
    frame_timestamps_ms: list[int],
    tracker_type: str | None = None,
) -> list[ReanalysisFrameRecord]:
    tracker_name, tracker_config_path = _resolve_tracker_config_path(tracker_type)
    analysis_root = _analysis_workspace_root(
        target_result_version_id=target_result_version_id,
        camera_id=camera_id,
        analysis_job_run_id=analysis_job_run_id,
    )
    frames_root = analysis_root / "frames"
    frames_root.mkdir(parents=True, exist_ok=False)
    try:
        try:
            run_bounded(
                [
                    "ffmpeg",
                    "-y",
                    "-vsync",
                    "0",
                    "-i",
                    str(playlist_path),
                    str(frames_root / "%06d.jpg"),
                ],
                kind="ffmpeg",
                timeout=120.0,
                check=True,
            )
        except subprocess.CalledProcessError as error:
            raise RunnerPreparationError(_format_subprocess_failure("ffmpeg extraction", error)) from error

        extracted_frame_paths = sorted(frames_root.glob("*.jpg"))
        if len(extracted_frame_paths) != len(frame_timestamps_ms):
            raise RunnerPreparationError(
                "Extracted frame count does not match probed media timing for reanalysis"
            )

        tracks_by_frame = _run_boxmot_tracking(
            camera_id=camera_id,
            frames_root=frames_root,
            tracker_name=tracker_name,
            tracker_config_path=tracker_config_path,
        )
    finally:
        _cleanup_analysis_workspace(frames_root=frames_root, analysis_root=analysis_root)

    frames: list[ReanalysisFrameRecord] = []
    for frame_number, frame_timestamp_ms in enumerate(frame_timestamps_ms, start=1):
        tracks = tracks_by_frame.get(frame_number, [])
        frames.append(
            ReanalysisFrameRecord(
                frame_index=frame_number,
                frame_timestamp_ms=frame_timestamp_ms,
                detections=[],
                tracks=tracks,
                track_points=[
                    {
                        "track_id": int(track["track_id"]),
                        "anchor_x": (float(track["bbox"][0]) + float(track["bbox"][2])) / 2.0,
                        "anchor_y": (float(track["bbox"][1]) + float(track["bbox"][3])) / 2.0,
                    }
                    for track in tracks
                ],
                events=[],
            )
        )
    return frames


def run_offline_reanalysis_job(
    *,
    db: Session,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int | None,
    window_start: datetime,
    window_end: datetime,
    target_result_version_id: int,
    analysis_job_run_id: int | None = None,
    tracker_type: str | None = None,
) -> list[ReanalysisBatch]:
    provider = get_history_media_provider()
    materialization_stream_session_id = stream_session_id
    try:
        provider_state = provider.materialize_window(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=materialization_stream_session_id,
            window_start=window_start,
            window_end=window_end,
        )
        playlist_path = provider.resolve_asset_path(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=materialization_stream_session_id,
            profile="primary",
            window_start=window_start,
            window_end=window_end,
            asset_name="index.m3u8",
        )
    except Exception as error:
        raise RunnerPreparationError(f"Failed to materialize history media window: {error}") from error
    resolved_stream_session_id = stream_session_id or provider_state.stream_session_id
    if resolved_stream_session_id is None:
        raise RunnerPreparationError(
            f"History media provider did not resolve a stream session for camera {camera_id}"
        )
    timeline_frame_timestamps_ms = _resolve_recording_frame_timestamps_ms(
        db=db,
        camera_id=camera_id,
        stream_session_id=int(resolved_stream_session_id),
        window_start=window_start,
        window_end=window_end,
    )
    effective_media_start = _resolve_effective_covered_media_start(
        db=db,
        camera_id=camera_id,
        stream_session_id=int(resolved_stream_session_id),
        window_start=window_start,
        window_end=window_end,
    )
    # Release any DB transaction/connection before long-running subprocess calls.
    with contextlib.suppress(Exception):
        db.rollback()

    base_frame_timestamps_ms = _probe_frame_timestamps_ms(playlist_path=playlist_path)
    if timeline_frame_timestamps_ms and len(timeline_frame_timestamps_ms) == len(base_frame_timestamps_ms):
        frame_timestamps_ms = timeline_frame_timestamps_ms
    else:
        leading_gap_offset_ms = max(
            int(
                round(
                    (_normalize_utc(effective_media_start) - _normalize_utc(window_start)).total_seconds()
                    * 1000.0
                )
            ),
            0,
        )
        frame_timestamps_ms = [
            leading_gap_offset_ms + frame_timestamp_ms
            for frame_timestamp_ms in base_frame_timestamps_ms
        ]
    frames = _frames_from_playlist(
        playlist_path=playlist_path,
        camera_id=camera_id,
        target_result_version_id=target_result_version_id,
        analysis_job_run_id=analysis_job_run_id,
        frame_timestamps_ms=frame_timestamps_ms,
        tracker_type=tracker_type,
    )

    return [
        ReanalysisBatch(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=resolved_stream_session_id,
            dataset_slug=f"offline-reanalysis-{camera_slug}",
            dataset_started_at=window_start.astimezone(UTC),
            batch_sequence=1,
            frames=frames,
        )
    ]


def run_live_startup_analysis_job(
    *,
    db: Session,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
    target_result_version_id: int,
    analysis_job_run_id: int | None = None,
) -> list[ReanalysisBatch]:
    live_window = get_live_session_media_provider().materialize_session_window(
        db,
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
    )
    with contextlib.suppress(Exception):
        db.rollback()

    frame_timestamps_ms = _probe_frame_timestamps_ms(playlist_path=live_window.playlist_path)
    frames = _frames_from_playlist(
        playlist_path=live_window.playlist_path,
        camera_id=camera_id,
        target_result_version_id=target_result_version_id,
        analysis_job_run_id=analysis_job_run_id,
        frame_timestamps_ms=frame_timestamps_ms,
    )
    return [
        ReanalysisBatch(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            dataset_slug=f"live-startup-{camera_slug}",
            dataset_started_at=live_window.media_start_at.astimezone(UTC),
            batch_sequence=1,
            frames=frames,
        )
    ]
