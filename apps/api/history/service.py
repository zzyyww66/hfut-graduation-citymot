from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from apps.api.analysis.binding_service import (
    ResolvedStreamAnalysisBinding,
    resolve_stream_analysis_binding,
)
from apps.api.db.models import AnalysisJob, AnalysisResultVersion, Camera, FrameResult, RecordingSegment, StreamSession
from apps.api.devices.service import list_cameras
from apps.api.history.schemas import (
    HistoryAnalysisJobSummaryRead,
    HistoryCameraOptionRead,
    HistoryMediaDescriptorRead,
    HistoryResultVersionOptionRead,
    HistorySelectionRead,
    HistoryTimelineItemRead,
    HistoryTimelineRead,
    HistoryWorkspaceChannelRead,
    HistoryWorkspaceDetailSummaryRead,
    HistoryWorkspaceSnapshotRead,
)
from apps.api.history.tickets import history_media_ticket_expires_at, issue_history_media_ticket
from apps.api.recordings.service import build_recording_gaps, ensure_camera_exists, list_recording_segments
from apps.api.results.schemas import ResultCoverageRead, ResultOverlayRead
from apps.api.results.service import (
    list_analysis_result_versions,
    query_camera_result_coverage,
    query_camera_result_overlay,
)
from apps.api.settings import get_settings

RESULT_INTERVAL_PADDING = timedelta(milliseconds=250)
ANCHOR_OVERLAY_TOLERANCE = timedelta(milliseconds=500)


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _timestamp_in_range(timestamp: datetime, *, start: datetime, end: datetime) -> bool:
    if start == end:
        return timestamp == start
    return start <= timestamp < end


def _resolve_primary_camera(
    available_cameras: list[Camera],
    *,
    camera_ids: list[int] | None,
    primary_camera_id: int | None,
) -> tuple[list[Camera], Camera]:
    if not available_cameras:
        raise ValueError("No cameras are available for history playback")

    camera_by_id = {camera.id: camera for camera in available_cameras}
    requested_ids = list(camera_ids or [])
    resolved_ids: list[int] = []

    invalid_requested_ids = [camera_id for camera_id in requested_ids if camera_id not in camera_by_id]
    if invalid_requested_ids:
        invalid_tokens = ", ".join(str(camera_id) for camera_id in invalid_requested_ids)
        if len(invalid_requested_ids) == 1:
            raise ValueError(f"Requested history camera {invalid_tokens} is not available")
        raise ValueError(f"Requested history cameras {invalid_tokens} are not available")

    if primary_camera_id is not None and primary_camera_id not in camera_by_id:
        raise ValueError(f"Requested primary history camera {primary_camera_id} is not available")

    if primary_camera_id is not None and primary_camera_id in camera_by_id:
        resolved_ids.append(primary_camera_id)
    for camera_id in requested_ids:
        if camera_id in camera_by_id and camera_id not in resolved_ids:
            resolved_ids.append(camera_id)

    if not resolved_ids:
        resolved_ids.append(available_cameras[0].id)

    selected_cameras = [camera_by_id[camera_id] for camera_id in resolved_ids]
    primary_camera = selected_cameras[0]
    return selected_cameras, primary_camera


def _default_anchor_at(
    db: Session,
    *,
    camera_id: int,
    result_version_id: int | None = None,
) -> datetime:
    # Pick an anchor where the forward window has recording + result coverage.
    # Use the start of the latest recording segment so the 30-second forward
    # window overlaps with actual video data.
    latest_segment = db.scalar(
        select(RecordingSegment)
        .where(
            RecordingSegment.camera_id == camera_id,
            RecordingSegment.status == "finalized",
        )
        .order_by(desc(RecordingSegment.start_timestamp), desc(RecordingSegment.id))
    )
    if latest_segment is not None:
        return _normalize_utc(latest_segment.start_timestamp)

    # No recordings at all — fall back to latest result frame
    frame_statement = select(FrameResult).where(FrameResult.camera_id == camera_id)
    if result_version_id is not None:
        frame_statement = frame_statement.where(FrameResult.analysis_result_version_id == result_version_id)
    latest_frame = db.scalar(frame_statement.order_by(desc(FrameResult.absolute_timestamp), desc(FrameResult.id)))
    if latest_frame is not None:
        return _normalize_utc(latest_frame.absolute_timestamp)

    return datetime.now(UTC)


def _build_result_timeline_items(
    *,
    start: datetime,
    end: datetime,
    overlay: ResultOverlayRead,
) -> list[HistoryTimelineItemRead]:
    frame_timestamps = sorted(_normalize_utc(frame.absolute_timestamp) for frame in overlay.frames)
    if not frame_timestamps:
        return [
            HistoryTimelineItemRead(
                kind="result_gap",
                start_timestamp=start,
                end_timestamp=end,
                label="Result gap",
            )
        ]

    cursor = start
    items: list[HistoryTimelineItemRead] = []
    for frame_timestamp in frame_timestamps:
        if frame_timestamp > cursor:
            items.append(
                HistoryTimelineItemRead(
                    kind="result_gap",
                    start_timestamp=cursor,
                    end_timestamp=frame_timestamp,
                    label="Result gap",
                )
            )
        coverage_end = min(frame_timestamp + RESULT_INTERVAL_PADDING, end)
        items.append(
            HistoryTimelineItemRead(
                kind="result_coverage",
                start_timestamp=frame_timestamp,
                end_timestamp=coverage_end,
                label="Result coverage",
            )
        )
        cursor = max(cursor, coverage_end)
    if cursor < end:
        items.append(
            HistoryTimelineItemRead(
                kind="result_gap",
                start_timestamp=cursor,
                end_timestamp=end,
                label="Result gap",
            )
        )
    return items


def query_history_timeline(
    db: Session,
    *,
    camera_id: int,
    anchor_at: datetime,
    start: datetime,
    end: datetime,
    result_version_id: int | None = None,
    coverage: ResultCoverageRead | None = None,
    overlay: ResultOverlayRead | None = None,
) -> HistoryTimelineRead:
    ensure_camera_exists(db, camera_id)
    normalized_start = _normalize_utc(start)
    normalized_end = _normalize_utc(end)
    normalized_anchor = _normalize_utc(anchor_at)

    segments = list_recording_segments(
        db,
        camera_id=camera_id,
        start=normalized_start,
        end=normalized_end,
    )
    gaps = build_recording_gaps(start=normalized_start, end=normalized_end, segments=segments)
    resolved_coverage = coverage or query_camera_result_coverage(
        db,
        camera_id,
        start=normalized_start,
        end=normalized_end,
        result_version_id=result_version_id,
    )
    resolved_overlay = overlay or query_camera_result_overlay(
        db,
        camera_id,
        start=normalized_start,
        end=normalized_end,
        result_version_id=result_version_id,
    )

    items: list[HistoryTimelineItemRead] = []
    for segment in segments:
        if segment.status == "finalized" and segment.integrity_flag == "ok":
            segment_start = max(_normalize_utc(segment.start_timestamp), normalized_start)
            segment_end = min(_normalize_utc(segment.end_timestamp), normalized_end)
            if segment_start >= segment_end:
                continue
            items.append(
                HistoryTimelineItemRead(
                    kind="recording_segment",
                    start_timestamp=segment_start,
                    end_timestamp=segment_end,
                    label="Recording coverage",
                )
            )

    for gap in gaps:
        reason = str(gap["reason"])
        items.append(
            HistoryTimelineItemRead(
                kind="degraded_segment" if reason == "degraded_segment" else "playback_gap",
                start_timestamp=_normalize_utc(gap["start_timestamp"]),
                end_timestamp=_normalize_utc(gap["end_timestamp"]),
                label="Degraded recording" if reason == "degraded_segment" else "Playback gap",
            )
        )

    items.extend(
        _build_result_timeline_items(
            start=normalized_start,
            end=normalized_end,
            overlay=resolved_overlay,
        )
    )
    items.sort(key=lambda item: (item.start_timestamp, item.end_timestamp, item.kind))

    return HistoryTimelineRead(
        camera_id=camera_id,
        anchor_at=normalized_anchor,
        items=items,
        alignment_warning_count_total=resolved_coverage.unaligned_frame_count,
    )


def _recording_state_at_anchor(anchor_at: datetime, *, timeline: HistoryTimelineRead) -> str:
    normalized_anchor = _normalize_utc(anchor_at)
    for item in timeline.items:
        if item.kind not in {"recording_segment", "playback_gap", "degraded_segment"}:
            continue
        if _timestamp_in_range(
            normalized_anchor,
            start=item.start_timestamp,
            end=item.end_timestamp,
        ):
            if item.kind == "playback_gap":
                return "gap"
            if item.kind == "degraded_segment":
                return "degraded"
            return "ready"
    return "gap"


def _overlay_state_at_anchor(anchor_at: datetime, *, overlay: ResultOverlayRead) -> tuple[str, str]:
    normalized_anchor = _normalize_utc(anchor_at)
    anchor_frames = [
        frame
        for frame in overlay.frames
        if abs((_normalize_utc(frame.absolute_timestamp) - normalized_anchor).total_seconds())
        <= ANCHOR_OVERLAY_TOLERANCE.total_seconds()
    ]
    if not anchor_frames:
        return "no_overlay", "No overlay coverage at anchor"
    if any(frame.alignment_status == "aligned" for frame in anchor_frames):
        return "ready", "Overlay aligned at anchor"
    if any(frame.alignment_status == "unaligned" for frame in anchor_frames):
        return "unaligned", "Overlay unaligned at anchor"
    return "degraded", "Overlay degraded at anchor"


def _channel_state(*, recording_state: str, overlay_state: str) -> str:
    if recording_state == "gap":
        return "gap"
    if recording_state == "degraded" or overlay_state in {"unaligned", "degraded"}:
        return "degraded"
    if overlay_state == "no_overlay":
        return "no_overlay"
    return "ready"


def _camera_has_windowed_media(
    db: Session,
    *,
    camera_id: int,
    start: datetime,
    end: datetime,
) -> bool:
    segments = list_recording_segments(db, camera_id=camera_id, start=start, end=end)
    return any(segment.status == "finalized" and segment.integrity_flag == "ok" for segment in segments)


def _demo_mp4_url(db: Session, *, camera_id: int) -> str | None:
    camera = db.get(Camera, camera_id)
    if camera is None:
        return None
    camera_slug = str(camera.slug)
    config = camera.config if isinstance(camera.config, dict) else {}
    hidden = config.get("demo_hidden_camera") if isinstance(config, dict) else None
    if isinstance(hidden, dict) and isinstance(hidden.get("original_slug"), str):
        camera_slug = str(hidden["original_slug"])

    settings = get_settings()
    h264_path = Path(settings.results_root / "videos-h264" / f"{camera_slug}.mp4")
    video_path = Path(settings.results_root / "videos" / f"{camera_slug}.mp4")
    if h264_path.is_file() or video_path.is_file():
        return f"{settings.api_prefix}/demo/videos/{camera_slug}.mp4"
    return None


def _build_media_descriptor(
    *,
    db: Session,
    user_id: int,
    camera_id: int,
    profile: str,
    window_start: datetime,
    window_end: datetime,
    ready: bool,
) -> HistoryMediaDescriptorRead:
    settings = get_settings()
    issued_at = datetime.now(UTC)
    expires_at = history_media_ticket_expires_at(
        window_start=window_start,
        window_end=window_end,
        issued_at=issued_at,
    )
    ticket = issue_history_media_ticket(
        user_id=user_id,
        camera_id=camera_id,
        profile=profile,
        window_start=window_start,
        window_end=window_end,
        issued_at=issued_at,
    )
    return HistoryMediaDescriptorRead(
        camera_id=camera_id,
        profile=profile,
        playlist_url=(
            f"{settings.api_prefix}/history/media/cameras/{camera_id}/{profile}/index.m3u8?ticket={ticket}"
        ),
        mp4_url=_demo_mp4_url(db, camera_id=camera_id),
        expires_at=expires_at,
        status="ready" if ready else "unavailable",
    )


def _active_monitoring_binding(
    db: Session,
    *,
    camera_id: int,
) -> ResolvedStreamAnalysisBinding | None:
    active_session = db.scalar(
        select(StreamSession)
        .where(
            StreamSession.camera_id == camera_id,
            StreamSession.stopped_at.is_(None),
        )
        .order_by(desc(StreamSession.started_at), desc(StreamSession.id))
    )
    if active_session is None:
        return None
    return resolve_stream_analysis_binding(
        db,
        stream_session=active_session,
    )


def _history_stream_session_id_for_window(
    db: Session,
    *,
    camera_id: int,
    window_start: datetime,
    window_end: datetime,
) -> int | None:
    from apps.api.history.provider import get_history_media_provider

    return get_history_media_provider().resolve_window_stream_session_id(
        db,
        camera_id=camera_id,
        stream_session_id=None,
        window_start=window_start,
        window_end=window_end,
    )


def build_history_workspace(
    db: Session,
    *,
    user_id: int,
    camera_ids: list[int] | None,
    anchor_at: datetime | None,
    primary_camera_id: int | None = None,
    result_version_id: int | None = None,
) -> HistoryWorkspaceSnapshotRead:
    settings = get_settings()
    available_cameras = list_cameras(db)
    selected_cameras, primary_camera = _resolve_primary_camera(
        available_cameras,
        camera_ids=camera_ids,
        primary_camera_id=primary_camera_id,
    )
    active_monitoring_binding = _active_monitoring_binding(
        db,
        camera_id=primary_camera.id,
    )
    active_monitoring_result_version_id = (
        None
        if active_monitoring_binding is None
        else active_monitoring_binding.active_result_version_id
    )
    requested_or_active_result_version_id = (
        result_version_id
        if result_version_id is not None
        else active_monitoring_result_version_id
    )
    active_monitoring_result_version = (
        db.get(AnalysisResultVersion, active_monitoring_result_version_id)
        if active_monitoring_result_version_id is not None
        else None
    )

    resolved_anchor_at = (
        _default_anchor_at(
            db,
            camera_id=primary_camera.id,
            result_version_id=requested_or_active_result_version_id,
        )
        if anchor_at is None
        else _normalize_utc(anchor_at)
    )
    window_seconds = min(settings.history_default_window_seconds, settings.history_max_window_seconds)
    window_start = resolved_anchor_at
    window_end = resolved_anchor_at + timedelta(seconds=window_seconds)

    timelines: list[HistoryTimelineRead] = []
    overlays: list[ResultOverlayRead] = []
    media_descriptors: list[HistoryMediaDescriptorRead] = []
    channels: list[HistoryWorkspaceChannelRead] = []

    for camera in selected_cameras:
        history_stream_session_id = _history_stream_session_id_for_window(
            db,
            camera_id=camera.id,
            window_start=window_start,
            window_end=window_end,
        )
        coverage = query_camera_result_coverage(
            db,
            camera.id,
            start=window_start,
            end=window_end,
            result_version_id=requested_or_active_result_version_id,
            stream_session_id=history_stream_session_id,
        )
        overlay = query_camera_result_overlay(
            db,
            camera.id,
            start=window_start,
            end=window_end,
            result_version_id=requested_or_active_result_version_id,
            stream_session_id=history_stream_session_id,
        )
        timeline = query_history_timeline(
            db,
            camera_id=camera.id,
            anchor_at=resolved_anchor_at,
            start=window_start,
            end=window_end,
            result_version_id=requested_or_active_result_version_id,
            coverage=coverage,
            overlay=overlay,
        )
        profile = "primary" if camera.id == primary_camera.id else "tile"
        media_descriptor = _build_media_descriptor(
            db=db,
            user_id=user_id,
            camera_id=camera.id,
            profile=profile,
            window_start=window_start,
            window_end=window_end,
            ready=_camera_has_windowed_media(
                db,
                camera_id=camera.id,
                start=window_start,
                end=window_end,
            ),
        )

        recording_state = _recording_state_at_anchor(resolved_anchor_at, timeline=timeline)
        overlay_state, overlay_label = _overlay_state_at_anchor(resolved_anchor_at, overlay=overlay)
        channel_state = _channel_state(
            recording_state=recording_state,
            overlay_state=overlay_state,
        )
        anchor_label = "Playback gap at anchor" if recording_state == "gap" else overlay_label

        timelines.append(timeline)
        overlays.append(overlay)
        media_descriptors.append(media_descriptor)
        channels.append(
            HistoryWorkspaceChannelRead(
                camera_id=camera.id,
                camera_slug=camera.slug,
                display_name=camera.name,
                channel_state=channel_state,
                recording_state=recording_state,
                overlay_state=overlay_state,
                anchor_label=anchor_label,
                focused=camera.id == primary_camera.id,
                media=media_descriptor,
            )
        )

    primary_channel = next(channel for channel in channels if channel.camera_id == primary_camera.id)
    primary_overlay = next(
        (overlay for overlay in overlays if overlay.camera_id == primary_camera.id),
        None,
    )
    selected_version_id = requested_or_active_result_version_id if requested_or_active_result_version_id is not None else (
        None if primary_overlay is None else primary_overlay.result_version_id
    )
    version_rows = list_analysis_result_versions(
        db,
        camera_id=primary_camera.id,
        window_start=window_start,
        window_end=window_end,
        include_selected_version_id=selected_version_id,
    )
    version_rows_by_id = {version.id: version for version in version_rows}
    if (
        active_monitoring_result_version_id is not None
        and active_monitoring_result_version_id != selected_version_id
        and active_monitoring_result_version_id not in version_rows_by_id
    ):
        active_monitoring_rows = list_analysis_result_versions(
            db,
            camera_id=primary_camera.id,
            window_start=window_start,
            window_end=window_end,
            include_selected_version_id=active_monitoring_result_version_id,
        )
        active_monitoring_version_row = next(
            (
                version
                for version in active_monitoring_rows
                if version.id == active_monitoring_result_version_id
            ),
            None,
        )
        if active_monitoring_version_row is not None:
            version_rows_by_id[active_monitoring_version_row.id] = active_monitoring_version_row
    version_rows = sorted(
        version_rows_by_id.values(),
        key=lambda version: (
            1 if version.source_type == "offline_reanalysis" else 0,
            version.created_at,
            version.id,
        ),
        reverse=True,
    )
    available_versions = [
        HistoryResultVersionOptionRead(
            id=version.id,
            slug=version.slug,
            source_type=version.source_type,
            display_name=version.display_name,
            availability_state=version.availability_state,
            is_selectable=version.is_active and version.availability_state == "covered",
            is_active_monitoring_version=version.id == active_monitoring_result_version_id,
            selected=version.id == selected_version_id,
        )
        for version in version_rows
    ]
    selected_version = next((version for version in available_versions if version.selected), None)
    if result_version_id is not None and selected_version is None:
        raise ValueError(f"Requested history result version {result_version_id} does not exist")
    detail_notes = [
        f"{channel.display_name}: {channel.anchor_label}"
        for channel in channels
        if channel.channel_state != "ready"
    ]
    if selected_version is not None and selected_version.availability_state == "no_coverage":
        detail_notes.append(f"Selected result version '{selected_version.slug}' has no coverage for this window.")
    if selected_version is not None and selected_version.availability_state == "incomplete":
        detail_notes.append(f"Selected result version '{selected_version.slug}' is incomplete for this window.")
    if selected_version is not None and selected_version.availability_state == "degraded":
        detail_notes.append(f"Selected result version '{selected_version.slug}' is degraded for this window.")
    recent_jobs = db.scalars(
        select(AnalysisJob)
        .where(AnalysisJob.requested_by_user_id == user_id)
        .order_by(desc(AnalysisJob.created_at), desc(AnalysisJob.id))
        .limit(get_settings().analysis_job_max_recent)
    ).all()

    return HistoryWorkspaceSnapshotRead(
        selection=HistorySelectionRead(
            anchor_at=resolved_anchor_at,
            window_start=window_start,
            window_end=window_end,
            primary_camera_id=primary_camera.id,
            camera_ids=[camera.id for camera in selected_cameras],
            result_version_id=selected_version_id,
        ),
        available_cameras=[
            HistoryCameraOptionRead(
                camera_id=camera.id,
                camera_slug=camera.slug,
                display_name=camera.name,
            )
            for camera in available_cameras
        ],
        available_result_versions=available_versions,
        selected_result_version=selected_version,
        recent_analysis_jobs=[
            HistoryAnalysisJobSummaryRead(
                id=job.id,
                status=job.status,
                progress_percent=job.progress_percent,
                primary_camera_id=job.primary_camera_id,
                target_result_version_id=job.target_result_version_id,
                target_result_version_slug=(
                    version.slug if (version := db.get(AnalysisResultVersion, job.target_result_version_id)) is not None else ""
                ),
                created_at=_normalize_utc(job.created_at),
                updated_at=_normalize_utc(job.updated_at),
            )
            for job in recent_jobs
        ],
        primary_channel=primary_channel,
        secondary_channels=[channel for channel in channels if channel.camera_id != primary_camera.id],
        detail_summary=HistoryWorkspaceDetailSummaryRead(
            anchor_at=resolved_anchor_at,
            window_start=window_start,
            window_end=window_end,
            primary_camera_id=primary_channel.camera_id,
            primary_camera_name=primary_channel.display_name,
            result_version_id=(
                selected_version.id
                if selected_version is not None
                else (
                    primary_overlay.result_version_id
                    if primary_overlay is not None
                    else requested_or_active_result_version_id
                )
            ),
            result_version_slug=(
                selected_version.slug
                if selected_version is not None
                else (None if primary_overlay is None else primary_overlay.result_version_slug)
            ),
            active_monitoring_result_version_id=active_monitoring_result_version_id,
            active_monitoring_result_version_slug=(
                None if active_monitoring_result_version is None else active_monitoring_result_version.slug
            ),
            active_monitoring_result_origin=(
                None
                if active_monitoring_binding is None
                else active_monitoring_binding.analysis_origin
            ),
            alignment_warning_count_total=sum(timeline.alignment_warning_count_total for timeline in timelines),
            notes=detail_notes,
        ),
        timelines=timelines,
        overlays=overlays,
        media=media_descriptors,
        export_capabilities={"snapshot": True, "clip": True},
        analysis_job_capabilities={"create": True, "poll": True},
        track_search_capabilities={"search": True, "detail": True},
        server_time=datetime.now(UTC),
    )


def resolve_history_media_asset(
    db: Session,
    *,
    camera_id: int,
    profile: str,
    window_start: datetime,
    window_end: datetime,
    asset_name: str,
) -> Path:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    from apps.api.history.provider import get_history_media_provider

    return get_history_media_provider().resolve_asset_path(
        db,
        camera_id=camera_id,
        camera_slug=camera.slug,
        stream_session_id=None,
        profile=profile,
        window_start=_normalize_utc(window_start),
        window_end=_normalize_utc(window_end),
        asset_name=asset_name,
    )
