from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
import shutil

import cv2
from sqlalchemy.orm import Session

from apps.api.db.models import HistoryExportAsset, HistoryExportJob
from apps.api.platform.subprocess import run_bounded
from apps.api.recordings.service import build_recording_gaps, list_recording_segments
from apps.api.results.schemas import ResultOverlayFrameRead
from apps.api.results.service import query_camera_result_overlay
from apps.api.settings import get_settings

OVERLAY_FRAME_TOLERANCE = timedelta(milliseconds=500)
SNAPSHOT_ANCHOR_FRAME_TOLERANCE = timedelta(milliseconds=500)


class HistoryExportRenderError(RuntimeError):
    """Raised when a history export cannot be materialized from the requested window."""


@dataclass(frozen=True)
class HistoryFrameSource:
    path: Path
    timestamp: datetime


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _timestamp_in_range(timestamp: datetime, *, start: datetime, end: datetime) -> bool:
    if start == end:
        return timestamp == start
    return start <= timestamp < end


def _segment_frame_paths(segment_path: Path) -> list[Path]:
    if not segment_path.exists() or not segment_path.is_dir():
        return []
    return sorted(frame_path for frame_path in segment_path.glob("frame-*.jpg") if frame_path.is_file())


def _segment_history_frames(
    segment,
    *,
    window_start: datetime,
    window_end: datetime,
) -> list[HistoryFrameSource]:
    frame_paths = _segment_frame_paths(Path(segment.local_path))
    if not frame_paths:
        return []

    normalized_start = _normalize_utc(window_start)
    normalized_end = _normalize_utc(window_end)
    segment_start = _normalize_utc(segment.start_timestamp)
    frame_interval_seconds = 1.0 / max(float(segment.fps), 1e-6)

    frame_sources: list[HistoryFrameSource] = []
    for frame_index, frame_path in enumerate(frame_paths):
        frame_timestamp = segment_start + timedelta(seconds=frame_index * frame_interval_seconds)
        if normalized_start <= frame_timestamp <= normalized_end:
            frame_sources.append(HistoryFrameSource(path=frame_path, timestamp=frame_timestamp))
    return frame_sources


def list_history_frames(
    db: Session,
    *,
    camera_id: int,
    window_start: datetime,
    window_end: datetime,
) -> list[HistoryFrameSource]:
    normalized_start = _normalize_utc(window_start)
    normalized_end = _normalize_utc(window_end)
    frame_sources: list[HistoryFrameSource] = []

    for segment in list_recording_segments(db, camera_id=camera_id, start=normalized_start, end=normalized_end):
        if segment.status != "finalized" or segment.integrity_flag != "ok":
            continue
        frame_sources.extend(
            _segment_history_frames(
                segment,
                window_start=normalized_start,
                window_end=normalized_end,
            )
        )

    frame_sources.sort(key=lambda frame_source: frame_source.timestamp)
    return frame_sources


def select_nearest_history_frame(
    db: Session,
    *,
    camera_id: int,
    anchor_at: datetime,
    window_start: datetime,
    window_end: datetime,
    tolerance: timedelta = SNAPSHOT_ANCHOR_FRAME_TOLERANCE,
) -> HistoryFrameSource | None:
    normalized_anchor = _normalize_utc(anchor_at)
    normalized_start = _normalize_utc(window_start)
    normalized_end = _normalize_utc(window_end)
    frame_sources: list[HistoryFrameSource] = []

    for segment in list_recording_segments(db, camera_id=camera_id, start=normalized_start, end=normalized_end):
        if segment.status != "finalized" or segment.integrity_flag != "ok":
            continue
        if not _timestamp_in_range(
            normalized_anchor,
            start=_normalize_utc(segment.start_timestamp),
            end=_normalize_utc(segment.end_timestamp),
        ):
            continue
        frame_sources.extend(
            _segment_history_frames(
                segment,
                window_start=normalized_start,
                window_end=normalized_end,
            )
        )
    if not frame_sources:
        return None
    nearest_frame_source = min(
        frame_sources,
        key=lambda frame_source: abs((frame_source.timestamp - normalized_anchor).total_seconds()),
    )
    delta_seconds = abs((nearest_frame_source.timestamp - normalized_anchor).total_seconds())
    if delta_seconds > tolerance.total_seconds():
        return None
    return nearest_frame_source


def anchor_has_recording_coverage(
    db: Session,
    *,
    camera_id: int,
    anchor_at: datetime,
) -> bool:
    normalized_anchor = _normalize_utc(anchor_at)
    epsilon = timedelta(microseconds=1)
    for segment in list_recording_segments(
        db,
        camera_id=camera_id,
        start=normalized_anchor - epsilon,
        end=normalized_anchor + epsilon,
    ):
        if segment.status != "finalized" or segment.integrity_flag != "ok":
            continue
        if _timestamp_in_range(
            normalized_anchor,
            start=_normalize_utc(segment.start_timestamp),
            end=_normalize_utc(segment.end_timestamp),
        ):
            return True
    return False


def _clip_export_framerate(
    *,
    frame_count: int,
    window_start: datetime,
    window_end: datetime,
) -> float:
    window_duration_seconds = max((_normalize_utc(window_end) - _normalize_utc(window_start)).total_seconds(), 0.001)
    return max(frame_count / window_duration_seconds, 1e-6)


def clip_window_overlaps_gap(
    db: Session,
    *,
    camera_id: int,
    window_start: datetime,
    window_end: datetime,
) -> bool:
    segments = list_recording_segments(db, camera_id=camera_id, start=window_start, end=window_end)
    return bool(build_recording_gaps(start=window_start, end=window_end, segments=segments))


def _nearest_overlay_frame(
    *,
    overlay_frames: list[ResultOverlayFrameRead],
    timestamp: datetime,
) -> ResultOverlayFrameRead | None:
    if not overlay_frames:
        return None

    normalized_timestamp = _normalize_utc(timestamp)
    nearest = min(
        overlay_frames,
        key=lambda overlay_frame: abs(
            (_normalize_utc(overlay_frame.absolute_timestamp) - normalized_timestamp).total_seconds()
        ),
    )
    delta = abs((_normalize_utc(nearest.absolute_timestamp) - normalized_timestamp).total_seconds())
    if delta > OVERLAY_FRAME_TOLERANCE.total_seconds():
        return None
    return nearest


def _render_frame(
    *,
    source_path: Path,
    target_path: Path,
    overlay_frame: ResultOverlayFrameRead | None,
) -> None:
    image = cv2.imread(str(source_path))
    if image is None:
        raise HistoryExportRenderError(f"Failed to read source frame {source_path}")

    if overlay_frame is not None:
        for track in overlay_frame.tracks:
            x1, y1, x2, y2 = [int(round(value)) for value in track.bbox]
            cv2.rectangle(image, (x1, y1), (x2, y2), (0, 220, 255), 2)
            cv2.putText(
                image,
                f"#{track.track_id}",
                (x1, max(18, y1 - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (0, 220, 255),
                1,
                cv2.LINE_AA,
            )

    target_path.parent.mkdir(parents=True, exist_ok=True)
    written = cv2.imwrite(str(target_path), image)
    if written is not True:
        raise HistoryExportRenderError(f"Failed to write rendered frame {target_path}")


def _build_asset(
    *,
    job: HistoryExportJob,
    asset_path: Path,
    content_type: str,
) -> HistoryExportAsset:
    if not asset_path.exists() or not asset_path.is_file():
        raise HistoryExportRenderError(f"History export asset {asset_path} was not created")

    materialized_at = datetime.now(UTC)
    asset_bytes = asset_path.read_bytes()
    return HistoryExportAsset(
        export_job_id=job.id,
        storage_path=str(asset_path),
        file_name=asset_path.name,
        content_type=content_type,
        file_size_bytes=len(asset_bytes),
        checksum=sha256(asset_bytes).hexdigest(),
        expires_at=materialized_at + timedelta(seconds=get_settings().history_export_asset_ttl_seconds),
    )


def materialize_snapshot_export(
    db: Session,
    *,
    job: HistoryExportJob,
    export_root: Path,
) -> HistoryExportAsset:
    frame_source = select_nearest_history_frame(
        db,
        camera_id=job.primary_camera_id,
        anchor_at=job.anchor_at,
        window_start=job.window_start,
        window_end=job.window_end,
    )
    if frame_source is None:
        if anchor_has_recording_coverage(db, camera_id=job.primary_camera_id, anchor_at=job.anchor_at):
            raise HistoryExportRenderError(
                "No recorded anchor frame exists within 0.5s of the requested snapshot time."
            )
        raise HistoryExportRenderError("Requested snapshot range falls inside a playback gap.")

    overlay_frame = None
    if job.include_overlays:
        overlay = query_camera_result_overlay(
            db,
            job.primary_camera_id,
            start=job.window_start,
            end=job.window_end,
            result_version_id=job.result_version_id,
        )
        overlay_frame = _nearest_overlay_frame(
            overlay_frames=overlay.frames,
            timestamp=job.anchor_at,
        )

    asset_path = export_root / f"history-export-{job.id}-snapshot.jpg"
    _render_frame(
        source_path=frame_source.path,
        target_path=asset_path,
        overlay_frame=overlay_frame,
    )
    return _build_asset(job=job, asset_path=asset_path, content_type="image/jpeg")


def materialize_clip_export(
    db: Session,
    *,
    job: HistoryExportJob,
    export_root: Path,
) -> HistoryExportAsset:
    if clip_window_overlaps_gap(
        db,
        camera_id=job.primary_camera_id,
        window_start=job.window_start,
        window_end=job.window_end,
    ):
        raise HistoryExportRenderError(
            "Clip export requires continuous playback coverage across the full requested window; gap detected."
        )

    frame_sources = list_history_frames(
        db,
        camera_id=job.primary_camera_id,
        window_start=job.window_start,
        window_end=job.window_end,
    )
    if not frame_sources:
        raise HistoryExportRenderError("Clip export could not find any recorded frames in the requested window.")

    overlay_frames: list[ResultOverlayFrameRead] = []
    if job.include_overlays:
        overlay = query_camera_result_overlay(
            db,
            job.primary_camera_id,
            start=job.window_start,
            end=job.window_end,
            result_version_id=job.result_version_id,
        )
        overlay_frames = overlay.frames

    frame_root = export_root / "frames"
    for frame_index, frame_source in enumerate(frame_sources):
        overlay_frame = None
        if overlay_frames:
            overlay_frame = _nearest_overlay_frame(
                overlay_frames=overlay_frames,
                timestamp=frame_source.timestamp,
            )
        _render_frame(
            source_path=frame_source.path,
            target_path=frame_root / f"frame-{frame_index:06d}.jpg",
            overlay_frame=overlay_frame,
        )

    try:
        asset_path = export_root / f"history-export-{job.id}-clip.mp4"
        export_framerate = _clip_export_framerate(
            frame_count=len(frame_sources),
            window_start=job.window_start,
            window_end=job.window_end,
        )
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-framerate",
            f"{export_framerate:.6f}",
            "-i",
            str(frame_root / "frame-%06d.jpg"),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(asset_path),
        ]
        completed = run_bounded(command, kind="ffmpeg", timeout=120.0)
        if completed.returncode != 0:
            raise HistoryExportRenderError(
                completed.stderr.strip() or completed.stdout.strip() or "ffmpeg failed while building the clip export."
            )

        return _build_asset(job=job, asset_path=asset_path, content_type="video/mp4")
    finally:
        shutil.rmtree(frame_root, ignore_errors=True)
