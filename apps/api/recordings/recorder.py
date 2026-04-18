from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy.exc import IntegrityError

from apps.api.recordings import DEFAULT_RECORDING_CODEC, DEFAULT_RECORDING_CONTAINER
from apps.api.recordings.service import (
    create_recording_segment,
    finalize_recording_segment,
    get_next_recording_segment_index,
    mark_recording_segment_failed,
    reconcile_recording_segment,
    reconcile_stale_recording_segments,
    touch_recording_segment,
)
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)


def _notify_post_processor(segment_id: int) -> None:
    """Queue ``segment_id`` for HLS precompute if the post-processor is enabled."""

    try:
        settings = get_settings()
    except Exception:  # pragma: no cover — settings load shouldn't fail here
        LOGGER.debug("recorder: could not read settings to enqueue post-processor", exc_info=True)
        return
    if not settings.recording_post_processor_enabled:
        return
    try:
        from apps.api.recordings.post_processor import get_recording_post_processor
    except Exception:
        LOGGER.debug("recorder: post-processor module unavailable", exc_info=True)
        return
    try:
        get_recording_post_processor().submit(segment_id)
    except Exception:
        LOGGER.debug("recorder: failed to enqueue segment %d for post-processing", segment_id, exc_info=True)


@dataclass(frozen=True)
class RecorderDescriptor:
    camera_id: int
    camera_slug: str
    stream_session_id: int
    source_type: str
    recordings_root: Path
    segment_duration_seconds: int
    retention_days: int
    database_url: str
    enabled: bool = True


class SegmentRecorder:
    def __init__(self, descriptor: RecorderDescriptor) -> None:
        self.descriptor = descriptor
        self._current_segment_id: int | None = None
        self._segment_started_at: datetime | None = None
        self._segment_dir: Path | None = None
        self._frame_count = 0
        self._latest_finalized_at: datetime | None = None

        if not descriptor.enabled:
            self._segment_index = 0
            return

        reconcile_stale_recording_segments(
            descriptor.database_url,
            camera_id=descriptor.camera_id,
            stream_session_id=descriptor.stream_session_id,
            last_error="recovered stale writing segment during recorder startup",
        )
        self._segment_index = get_next_recording_segment_index(
            descriptor.database_url,
            camera_id=descriptor.camera_id,
            stream_session_id=descriptor.stream_session_id,
        )

    def has_frames(self) -> bool:
        return self._frame_count > 0

    def is_open(self) -> bool:
        return self._current_segment_id is not None

    @property
    def current_segment_id(self) -> int | None:
        return self._current_segment_id

    @property
    def latest_finalized_at(self) -> datetime | None:
        return self._latest_finalized_at

    def prepare_for_capture(self, captured_at: datetime) -> None:
        if not self.descriptor.enabled:
            return
        if self.descriptor.source_type == "rtsp":
            return
        if self._current_segment_id is None or self._segment_started_at is None:
            self._open_segment(captured_at)

    def _merge_error_messages(self, *parts: str | None) -> str | None:
        messages: list[str] = []
        for part in parts:
            if part is None:
                continue
            normalized = part.strip()
            if normalized and normalized not in messages:
                messages.append(normalized)
        return "; ".join(messages) if messages else None

    def _reset_current_segment_state(self, *, completed_at: datetime) -> None:
        self._current_segment_id = None
        self._segment_started_at = None
        self._segment_dir = None
        self._frame_count = 0
        self._latest_finalized_at = completed_at
        self._segment_index += 1

    def append_frame(self, frame: np.ndarray, *, captured_at: datetime) -> None:
        if not self.descriptor.enabled:
            return
        self.prepare_for_capture(captured_at)
        if self.descriptor.source_type == "rtsp":
            return
        if not isinstance(frame, np.ndarray):
            raise TypeError(f"Expected ndarray frame, got {type(frame).__name__}")

        assert self._segment_dir is not None
        frame_path = self._segment_dir / f"frame-{self._frame_count:06d}.jpg"
        if not cv2.imwrite(str(frame_path), frame):
            raise OSError(f"Failed to persist frame to {frame_path}")

        self._frame_count += 1
        touch_recording_segment(
            self.descriptor.database_url,
            self._current_segment_id,
            end_timestamp=captured_at,
            frame_count=self._frame_count,
        )
        if (
            captured_at - self._segment_started_at
        ).total_seconds() >= self.descriptor.segment_duration_seconds:
            self.finalize(status="finalized", integrity_flag="ok", finished_at=captured_at)

    def finalize(
        self,
        *,
        status: str,
        integrity_flag: str,
        finished_at: datetime | None = None,
        last_error: str | None = None,
    ) -> None:
        if not self.descriptor.enabled:
            return
        if self._current_segment_id is None or self._segment_started_at is None or self._segment_dir is None:
            return

        completed_at = finished_at or datetime.now(UTC)
        metadata_error: Exception | None = None
        final_error = last_error
        metadata = {
            "camera_id": self.descriptor.camera_id,
            "stream_session_id": self.descriptor.stream_session_id,
            "segment_index": self._segment_index,
            "start_timestamp": self._segment_started_at.isoformat(),
            "end_timestamp": completed_at.isoformat(),
            "frame_count": self._frame_count,
            "fps": self._frame_count
            / max((completed_at - self._segment_started_at).total_seconds(), 1e-6),
            "status": status,
            "integrity_flag": integrity_flag,
        }
        try:
            (self._segment_dir / "metadata.json").write_text(
                json.dumps(metadata, indent=2),
                encoding="utf-8",
            )
        except Exception as error:
            metadata_error = error
            final_error = self._merge_error_messages(last_error, f"metadata write failed: {error}")

        segment_id = self._current_segment_id
        frame_count = self._frame_count
        try:
            if metadata_error is None:
                finalize_recording_segment(
                    self.descriptor.database_url,
                    segment_id,
                    end_timestamp=completed_at,
                    status=status,
                    integrity_flag=integrity_flag,
                    frame_count=frame_count,
                    last_error=final_error,
                )
            else:
                reconcile_recording_segment(
                    self.descriptor.database_url,
                    segment_id,
                    end_timestamp=completed_at,
                    last_error=final_error,
                )
        except Exception as error:
            compensation_error = self._merge_error_messages(final_error, str(error))
            mark_recording_segment_failed(
                self.descriptor.database_url,
                segment_id,
                end_timestamp=completed_at,
                frame_count=frame_count,
                last_error=compensation_error,
            )
            self._reset_current_segment_state(completed_at=completed_at)
            raise

        if metadata_error is None and status == "finalized" and integrity_flag == "ok":
            _notify_post_processor(segment_id)

        self._reset_current_segment_state(completed_at=completed_at)
        if metadata_error is not None:
            raise metadata_error

    def _segment_dir_for_index(self, captured_at: datetime, segment_index: int) -> Path:
        hour_bucket = captured_at.strftime("%Y/%m/%d/%H")
        return (
            self.descriptor.recordings_root
            / self.descriptor.camera_slug
            / hour_bucket
            / str(self.descriptor.stream_session_id)
            / f"segment-{segment_index:06d}"
        )

    def _open_segment(self, captured_at: datetime) -> None:
        candidate_index = self._segment_index

        while True:
            segment_dir = self._segment_dir_for_index(captured_at, candidate_index)
            segment_dir.mkdir(parents=True, exist_ok=True)
            try:
                segment_id = create_recording_segment(
                    self.descriptor.database_url,
                    camera_id=self.descriptor.camera_id,
                    stream_session_id=self.descriptor.stream_session_id,
                    segment_index=candidate_index,
                    start_timestamp=captured_at,
                    local_path=str(segment_dir),
                    container=DEFAULT_RECORDING_CONTAINER,
                    codec=DEFAULT_RECORDING_CODEC,
                    retention_expires_at=captured_at + timedelta(days=self.descriptor.retention_days),
                )
            except IntegrityError:
                candidate_index += 1
                continue

            self._segment_index = candidate_index
            self._segment_dir = segment_dir
            self._segment_started_at = captured_at
            self._current_segment_id = segment_id
            return
