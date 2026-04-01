from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models import RecordingSegment
from apps.api.history import HISTORY_MEDIA_PROFILES
from apps.api.realtime.media import (
    RealtimeHlsSessionState,
    RecordingSegmentHlsProvider,
    _OutputSegment,
    _SourceSegment,
)


class HistorySegmentHlsProvider(RecordingSegmentHlsProvider):
    def materialize_window(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> RealtimeHlsSessionState:
        normalized_start = self._normalize_utc(window_start)
        normalized_end = self._normalize_utc(window_end)
        if normalized_start >= normalized_end:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                status="unavailable",
                error="History media window is invalid",
            )

        source_rows = self._list_window_source_segment_rows(
            db,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            window_start=normalized_start,
            window_end=normalized_end,
        )
        source_segments = self._list_source_segments(source_rows)
        if not source_segments:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                status="unavailable",
                error="No recording segments overlap the requested history window",
            )

        stream_root = self._window_root(
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            window_start=normalized_start,
            window_end=normalized_end,
        )
        stream_root.mkdir(parents=True, exist_ok=True)

        output_segments, _asset_sequences, _next_sequence_number = self._build_output_segments(
            source_segments,
            existing_asset_sequences={},
            next_sequence_number=0,
        )
        profiles = {
            profile: self._materialize_profile(
                profile_root=stream_root / profile,
                profile=profile,
                output_segments=output_segments,
            )
            for profile in HISTORY_MEDIA_PROFILES
        }
        latest_segment_end = max(
            (self._normalize_utc(segment.row.end_timestamp) for segment in source_segments),
            default=None,
        )
        return RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=stream_root,
            profiles=profiles,
            latest_segment_end=latest_segment_end,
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
        window_start: datetime,
        window_end: datetime,
        asset_name: str,
    ) -> Path:
        if profile not in HISTORY_MEDIA_PROFILES:
            raise ValueError(f"Unsupported history media profile: {profile}")

        media_state = self.materialize_window(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            window_start=window_start,
            window_end=window_end,
        )
        profile_state = media_state.profiles.get(profile)
        if profile_state is None:
            raise ValueError(f"History media is not ready for camera {camera_id} profile {profile}")
        if profile_state.status == "degraded":
            raise RuntimeError(profile_state.error or f"History media is degraded for camera {camera_id} profile {profile}")
        if profile_state.status != "ready":
            raise ValueError(f"History media is not ready for camera {camera_id} profile {profile}")

        candidate = (
            profile_state.playlist_path
            if asset_name == "index.m3u8"
            else profile_state.playlist_path.parent / asset_name
        )
        if asset_name != "index.m3u8" and asset_name not in profile_state.asset_names:
            raise ValueError(f"History media asset {asset_name} does not exist")
        if not candidate.exists() or not candidate.is_file():
            raise ValueError(f"History media asset {asset_name} does not exist")
        return candidate

    def _window_root(
        self,
        *,
        camera_slug: str,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> Path:
        session_token = "none" if stream_session_id is None else str(stream_session_id)
        start_token = self._normalize_utc(window_start).strftime("%Y%m%dT%H%M%S")
        end_token = self._normalize_utc(window_end).strftime("%Y%m%dT%H%M%S")
        return self._hls_root / "history" / camera_slug / session_token / f"{start_token}-{end_token}"

    def _list_window_source_segment_rows(
        self,
        db: Session,
        *,
        camera_id: int,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> list[RecordingSegment]:
        statement = (
            select(RecordingSegment)
            .where(
                RecordingSegment.camera_id == camera_id,
                RecordingSegment.start_timestamp < window_end,
                RecordingSegment.end_timestamp > window_start,
                RecordingSegment.status == "finalized",
                RecordingSegment.integrity_flag == "ok",
                RecordingSegment.frame_count > 0,
            )
            .order_by(
                RecordingSegment.start_timestamp.desc(),
                RecordingSegment.segment_index.desc(),
                RecordingSegment.id.desc(),
            )
        )
        if stream_session_id is not None:
            statement = statement.where(RecordingSegment.stream_session_id == stream_session_id)
        return list(db.scalars(statement).all())

    def _build_output_segments(
        self,
        source_segments: list[_SourceSegment],
        *,
        existing_asset_sequences: dict[str, int],
        next_sequence_number: int,
    ) -> tuple[list[_OutputSegment], dict[str, int], int]:
        output_segments: list[_OutputSegment] = []
        active_asset_sequences = dict(existing_asset_sequences)

        for source_segment in source_segments:
            frames_per_segment = max(int(round(source_segment.fps * self._segment_seconds)), 1)
            total_frames = max(source_segment.frame_count, 1)
            source_token = f"{int(source_segment.row.id):06d}"
            chunk_index = 0

            for start_frame in range(0, total_frames, frames_per_segment):
                frame_count = min(frames_per_segment, total_frames - start_frame)
                output_name = f"segment-{source_token}-part-{chunk_index:06d}.ts"
                sequence_number = active_asset_sequences.get(output_name)
                if sequence_number is None:
                    sequence_number = next_sequence_number
                    next_sequence_number += 1
                    active_asset_sequences[output_name] = sequence_number
                output_segments.append(
                    _OutputSegment(
                        source_segment=source_segment,
                        output_name=output_name,
                        sequence_number=sequence_number,
                        start_frame=start_frame,
                        frame_count=frame_count,
                        duration_seconds=max(frame_count / source_segment.fps, 0.001),
                    )
                )
                chunk_index += 1

        live_window_asset_names = {
            output_segment.output_name
            for output_segment in output_segments[-self._playlist_length :]
        }
        return (
            output_segments,
            {
                asset_name: active_asset_sequences[asset_name]
                for asset_name in live_window_asset_names
            },
            next_sequence_number,
        )

    def _normalize_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
