from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
import shutil
import subprocess
import tempfile

from sqlalchemy.orm import Session

from apps.api.history.provider import get_history_media_provider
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


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _resolve_frozen_tracker_config_path() -> Path:
    tracker_config = str(PHASE_ONE_TRACKING_BASELINE["tracker_config"])
    config_path = (_repo_root() / tracker_config).resolve()
    if not config_path.exists():
        raise RunnerPreparationError(f"Frozen tracker_config does not exist: {config_path}")
    return config_path


def _probe_frame_timestamps_ms(*, playlist_path: Path) -> list[int]:
    try:
        completed = subprocess.run(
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
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as error:
        raise RunnerPreparationError(
            f"ffprobe failed to inspect history media timing with exit code {error.returncode}"
        ) from error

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


def run_offline_reanalysis_job(
    *,
    db: Session,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int | None,
    window_start: datetime,
    window_end: datetime,
    target_result_version_id: int,
) -> list[ReanalysisBatch]:
    baseline = dict(PHASE_ONE_TRACKING_BASELINE)
    tracker_config_path = _resolve_frozen_tracker_config_path()
    provider = get_history_media_provider()
    materialization_stream_session_id = None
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
    frame_timestamps_ms = _probe_frame_timestamps_ms(playlist_path=playlist_path)

    analysis_root = get_settings().analysis_jobs_root / str(target_result_version_id) / str(camera_id)
    frames_root = analysis_root / "frames"
    if analysis_root.exists():
        shutil.rmtree(analysis_root, ignore_errors=True)
    frames_root.mkdir(parents=True, exist_ok=True)

    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-vsync",
                "0",
                "-i",
                str(playlist_path),
                str(frames_root / "%06d.jpg"),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as error:
        raise RunnerPreparationError(
            f"ffmpeg extraction failed with exit code {error.returncode}"
        ) from error
    extracted_frame_paths = sorted(frames_root.glob("*.jpg"))
    if len(extracted_frame_paths) != len(frame_timestamps_ms):
        raise RunnerPreparationError(
            "Extracted frame count does not match probed history media timing for offline reanalysis"
        )

    with tempfile.TemporaryDirectory(prefix=f"phase8-offline-reanalysis-{camera_id}-") as run_root:
        try:
            subprocess.run(
                [
                    "uv",
                    "run",
                    "python",
                    "-m",
                    "boxmot.engine.cli",
                    "track",
                    str(baseline["detector"]),
                    str(baseline["reid"]),
                    str(baseline["tracker"]),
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
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as error:
            raise TrackerExecutionError(
                f"BoxMOT tracking failed with exit code {error.returncode}"
            ) from error

        tracks_by_frame: dict[int, list[dict[str, object]]] = {}
        txt_files = sorted((Path(run_root) / "offline-reanalysis" / "labels").glob("*.txt"))
        if txt_files:
            try:
                with txt_files[0].open("r", encoding="utf-8") as handle:
                    for raw_line in handle:
                        line = raw_line.strip()
                        if not line:
                            continue
                        frame_token, track_token, x, y, w, h, score, class_id, *_rest = line.split(",")
                        frame_number = int(frame_token)
                        if frame_number < 1 or frame_number > len(frame_timestamps_ms):
                            raise TrackerExecutionError(
                                f"BoxMOT tracking emitted out-of-range frame {frame_number} for camera {camera_id}"
                            )
                        tracks_by_frame.setdefault(frame_number, []).append(
                            {
                                "track_id": int(track_token),
                                "bbox": [
                                    float(x),
                                    float(y),
                                    float(x) + float(w),
                                    float(y) + float(h),
                                ],
                                "score": float(score),
                                "class_id": int(class_id),
                            }
                        )
            except TrackerExecutionError:
                raise
            except Exception as error:
                raise TrackerExecutionError(
                    f"Failed to parse BoxMOT tracking output for camera {camera_id}: {error}"
                ) from error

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

    resolved_stream_session_id = stream_session_id or provider_state.stream_session_id
    if resolved_stream_session_id is None:
        raise RunnerPreparationError(
            f"History media provider did not resolve a stream session for camera {camera_id}"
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
