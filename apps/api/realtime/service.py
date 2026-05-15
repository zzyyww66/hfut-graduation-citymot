from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Iterable

from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.analysis.binding_service import (
    ResolvedStreamAnalysisBinding,
    resolve_active_result_version_id_for_session,
    resolve_stream_analysis_bindings,
)
from apps.api.db.models import (
    Camera,
    FrameResult,
    PlatformRuntimeEvent,
    PlatformRuntimeEventState,
    RealtimeOperatorPreference,
    StreamSession,
)
from apps.api.events import BEHAVIOR_EVENT_TYPES, OPERATIONAL_EVENT_TYPES
from apps.api.devices.runtime import get_ingestion_runtime_manager
from apps.api.devices.service import list_active_stream_sessions, list_cameras
from apps.api.recordings.service import get_camera_recording_status, list_camera_recording_statuses
from apps.api.results.schemas import CameraResultStatusRead, ResultOverlayRead
from apps.api.results.service import (
    list_camera_latest_frame_summaries,
    list_camera_result_statuses,
    query_camera_result_overlay,
)
from apps.api.realtime import REALTIME_EVENT_SEVERITIES
from apps.api.realtime.event_hub import (
    get_realtime_event_hub,
    publish_dashboard_snapshot_refreshed,
    publish_focus_updated,
)
from apps.api.realtime.focus import FocusCandidate, FocusPolicy, resolve_focus_transition
from apps.api.realtime.media import RealtimeHlsProfileState
from apps.api.realtime.publication_policy import PublicationPolicy, resolve_published_camera_ids
from apps.api.realtime.projection_revision import (
    advance_realtime_projection_revision,
    read_realtime_projection_revision,
)
from apps.api.realtime.provider import get_realtime_media_provider
from apps.api.realtime.schemas import (
    RealtimeChannelSummaryRead,
    RealtimeDashboardSnapshotRead,
    RealtimeEventRead,
    RealtimeFocusStateRead,
    RealtimeFocusUpdate,
    RealtimeMediaDescriptorRead,
)
from apps.api.realtime.tickets import issue_media_ticket, issue_ws_ticket
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _PlatformRuntimeEventCandidate:
    camera_id: int | None
    stream_session_id: int | None
    event_type: str
    severity: str
    title: str
    detail: str | None
    focus_recommended: bool = False
    focus_reason: str | None = None


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _isoformat_z(value: datetime) -> str:
    return _normalize_utc(value).isoformat().replace("+00:00", "Z")


def _coalesce_error(*values: str | None) -> str | None:
    for value in values:
        if value is None:
            continue
        normalized = value.strip()
        if normalized:
            return normalized
    return None


def _result_freshness(status: CameraResultStatusRead | None, *, now: datetime) -> str:
    if status is None or status.latest_frame_timestamp is None:
        return "missing"
    latest_frame_timestamp = _normalize_utc(status.latest_frame_timestamp)
    if now - latest_frame_timestamp <= timedelta(minutes=5):
        return "fresh"
    return "stale"


def _has_active_overlay_coverage(
    db: Session,
    *,
    camera_id: int,
    active_session: StreamSession,
    analysis_binding: ResolvedStreamAnalysisBinding,
) -> bool:
    if analysis_binding.active_result_version_id is None:
        return False

    return (
        db.scalar(
            select(FrameResult.id)
            .where(
                FrameResult.camera_id == camera_id,
                FrameResult.stream_session_id == active_session.id,
                FrameResult.analysis_result_version_id == analysis_binding.active_result_version_id,
            )
            .order_by(desc(FrameResult.absolute_timestamp), desc(FrameResult.id))
            .limit(1)
        )
        is not None
    )


def _resolve_overlay_status(
    db: Session,
    *,
    camera_id: int,
    active_session: StreamSession | None,
    analysis_binding: ResolvedStreamAnalysisBinding | None,
    now: datetime,
) -> tuple[str, str]:
    del now
    if active_session is None:
        return "no_active_result_version", "No active stream session is available for realtime overlay."

    if analysis_binding is None or analysis_binding.active_result_version_id is None:
        return "no_active_result_version", "The current stream session has no active monitoring result version."

    failure_reason = _coalesce_error(
        analysis_binding.analysis_failure_reason,
        active_session.last_error,
    )
    if failure_reason is not None or analysis_binding.analysis_failure_stage is not None:
        return "analysis_failed", failure_reason or "Analysis failed to produce realtime overlay."

    if analysis_binding.analysis_state == "video_only_degraded":
        return "analysis_failed", "Analysis failed to produce realtime overlay."

    if analysis_binding.analysis_state == "starting_analysis" or analysis_binding.active_analysis_job_id is not None:
        return "analysis_running", "Analysis is running and overlay will appear when results are ready."

    if not _has_active_overlay_coverage(
        db,
        camera_id=camera_id,
        active_session=active_session,
        analysis_binding=analysis_binding,
    ):
        runtime_manager = get_ingestion_runtime_manager()
        result_snap = runtime_manager.get_result_snapshot(camera_id)
        if result_snap is not None and result_snap.last_publish_error is not None:
            return (
                "no_result_coverage",
                f"Result ingest pending (retrying): {result_snap.last_publish_error}",
            )
        if result_snap is not None and result_snap.replay_state in ("idle", "retrying"):
            return "no_result_coverage", "Result data is being ingested; overlay will appear shortly."
        return "no_result_coverage", "The active monitoring result version has no overlay coverage yet."

    return "ready", "Overlay is ready for the current monitoring session."


def _event_priority(event: RealtimeEventRead) -> int:
    if event.severity == "critical":
        return 100
    if event.severity == "warning":
        return 90
    return 70


def _focus_priority_adjustment(channel: RealtimeChannelSummaryRead | None) -> int:
    if channel is None:
        return -20

    adjustment = 0
    normalized_stream_status = channel.stream_status.lower()
    if normalized_stream_status in {"degraded", "failed", "offline", "stopped", "idle"}:
        adjustment -= 12
    elif normalized_stream_status not in {"running", "healthy"}:
        adjustment -= 4

    normalized_recording_health = channel.recording_health.lower()
    if normalized_recording_health in {"degraded", "failed", "warning"}:
        adjustment -= 8
    elif normalized_recording_health in {"stale", "idle"}:
        adjustment -= 5

    normalized_result_freshness = channel.result_freshness.lower()
    if "missing" in normalized_result_freshness:
        adjustment -= 10
    elif "stale" in normalized_result_freshness:
        adjustment -= 6

    if channel.latest_error is not None:
        adjustment -= 4

    return adjustment


def _refresh_platform_history_events(
    history_events: list[RealtimeEventRead],
    active_events: list[RealtimeEventRead],
) -> list[RealtimeEventRead]:
    refreshed_history = list(history_events)
    index_by_event_id = {
        event.event_id: index
        for index, event in enumerate(refreshed_history)
        if event.source_kind == "platform"
    }
    for active_event in active_events:
        history_index = index_by_event_id.get(active_event.event_id)
        if history_index is None:
            continue
        refreshed_history[history_index] = active_event
    return refreshed_history


def _event_ranking_key(
    event: RealtimeEventRead,
    *,
    channels_by_camera: dict[int, RealtimeChannelSummaryRead],
) -> tuple[int, datetime, str]:
    return (
        _event_priority(event) + _focus_priority_adjustment(channels_by_camera.get(event.camera_id)),
        event.occurred_at,
        event.event_id,
    )


def _select_best_focus_event(
    events: Iterable[RealtimeEventRead],
    *,
    channels_by_camera: dict[int, RealtimeChannelSummaryRead],
    camera_id: int | None = None,
) -> RealtimeEventRead | None:
    best_event: RealtimeEventRead | None = None
    for event in events:
        if event.camera_id is None or not event.focus_recommended:
            continue
        if camera_id is not None and event.camera_id != camera_id:
            continue
        if best_event is None:
            best_event = event
            continue
        if _event_ranking_key(event, channels_by_camera=channels_by_camera) > _event_ranking_key(
            best_event,
            channels_by_camera=channels_by_camera,
        ):
            best_event = event

    return best_event


def _build_focus_candidate(
    events: Iterable[RealtimeEventRead],
    *,
    channels_by_camera: dict[int, RealtimeChannelSummaryRead],
) -> FocusCandidate | None:
    best_event = _select_best_focus_event(
        events,
        channels_by_camera=channels_by_camera,
    )

    if best_event is None:
        return None

    return FocusCandidate(
        camera_id=best_event.camera_id,
        priority=_event_priority(best_event)
        + _focus_priority_adjustment(channels_by_camera.get(best_event.camera_id)),
        reason=best_event.focus_reason or f"event:{best_event.event_type}",
    )


def _build_current_focus_candidate(
    *,
    current_camera_id: int | None,
    channels_by_camera: dict[int, RealtimeChannelSummaryRead],
    recent_events: Iterable[RealtimeEventRead],
    result_statuses: dict[int, CameraResultStatusRead],
) -> FocusCandidate:
    if current_camera_id is None:
        return FocusCandidate(camera_id=None, priority=0, reason="steady_state")

    best_current_event = _select_best_focus_event(
        recent_events,
        channels_by_camera=channels_by_camera,
        camera_id=current_camera_id,
    )
    if best_current_event is not None:
        return FocusCandidate(
            camera_id=current_camera_id,
            priority=_event_priority(best_current_event)
            + _focus_priority_adjustment(channels_by_camera.get(current_camera_id)),
            reason=best_current_event.focus_reason or f"event:{best_current_event.event_type}",
        )

    current_status = result_statuses.get(current_camera_id)
    if current_status is not None and current_status.latest_error is not None:
        return FocusCandidate(
            camera_id=current_camera_id,
            priority=45 + _focus_priority_adjustment(channels_by_camera.get(current_camera_id)),
            reason="event:channel_error",
        )

    return FocusCandidate(
        camera_id=current_camera_id,
        priority=50 + _focus_priority_adjustment(channels_by_camera.get(current_camera_id)),
        reason="steady_state",
    )


def _persist_effective_focus_state(
    db: Session,
    *,
    preference: RealtimeOperatorPreference | None,
    user_id: int,
    mode: str,
    auto_follow_enabled: bool,
    current_camera_id: int | None,
    manual_camera_id: int | None,
    switched_at: datetime,
) -> None:
    if current_camera_id is None and preference is None:
        return

    preference_row = preference
    if preference_row is None:
        preference_row = RealtimeOperatorPreference(
            user_id=user_id,
            focus_mode=mode,
            auto_follow_enabled=auto_follow_enabled,
        )

    changed = False
    if preference_row.focus_mode != mode:
        preference_row.focus_mode = mode
        changed = True
    if preference_row.auto_follow_enabled != auto_follow_enabled:
        preference_row.auto_follow_enabled = auto_follow_enabled
        changed = True
    if preference_row.last_manual_camera_id != manual_camera_id:
        preference_row.last_manual_camera_id = manual_camera_id
        changed = True

    if preference_row.locked_camera_id != current_camera_id:
        preference_row.locked_camera_id = current_camera_id
        preference_row.last_focus_changed_at = switched_at
        changed = True
    elif current_camera_id is not None and preference_row.last_focus_changed_at is None:
        preference_row.last_focus_changed_at = switched_at
        changed = True

    if preference is None or changed:
        db.add(preference_row)
        db.commit()


def _mark_focused_channels(
    channels: list[RealtimeChannelSummaryRead],
    *,
    focus_camera_id: int | None,
) -> list[RealtimeChannelSummaryRead]:
    return [
        channel.model_copy(
            update={"focused": channel.camera_id == focus_camera_id},
        )
        for channel in channels
    ]


def _refresh_channel_projection_state(
    channels: list[RealtimeChannelSummaryRead],
    *,
    focus_camera_id: int | None,
    recent_events: list[RealtimeEventRead],
    active_alert_counts: dict[int, int],
) -> list[RealtimeChannelSummaryRead]:
    focus_recommended_cameras = {
        event.camera_id
        for event in recent_events
        if event.camera_id is not None and event.focus_recommended
    }
    return [
        channel.model_copy(
            update={
                "alert_count": active_alert_counts.get(channel.camera_id, 0),
                "focus_recommended": channel.camera_id in focus_recommended_cameras,
                "focused": channel.camera_id == focus_camera_id,
            }
        )
        for channel in channels
    ]


def build_dashboard_snapshot(db: Session, user_id: int) -> RealtimeDashboardSnapshotRead:
    now = datetime.now(UTC)
    settings = get_settings()
    (
        cameras,
        result_statuses,
        active_sessions_by_camera,
        analysis_bindings_by_session_id,
        recording_statuses,
        result_events,
        platform_events,
    ) = _load_dashboard_context(db)
    recent_events = combine_realtime_events_by_recency(result_events, platform_events)
    channels = build_channel_summaries(
        db,
        cameras=cameras,
        result_statuses=result_statuses,
        recording_statuses=recording_statuses,
        active_sessions_by_camera=active_sessions_by_camera,
        analysis_bindings_by_session_id=analysis_bindings_by_session_id,
        focus_camera_id=None,
        recent_events=recent_events,
        active_alert_counts={},
        now=now,
    )
    focus = resolve_focus_state(
        db,
        user_id=user_id,
        channels=channels,
        result_statuses=result_statuses,
        recent_events=recent_events,
        now=now,
    )
    channels = _mark_focused_channels(channels, focus_camera_id=focus.camera_id)
    publication_policy = settings.realtime_publication_policy
    media = build_media_descriptors(
        db=db,
        user_id=user_id,
        channels=channels,
        focus_camera_id=focus.camera_id,
        publication_policy=publication_policy,
        eager_secondary_limit=settings.realtime_dashboard_eager_secondary_limit,
        ttl_seconds=settings.realtime_media_ticket_ttl_seconds,
        now=now,
    )
    active_platform_events = build_platform_runtime_events(
        db=db,
        cameras=cameras,
        channels=channels,
        result_statuses=result_statuses,
        recording_statuses=recording_statuses,
        active_sessions_by_camera=active_sessions_by_camera,
        media=media,
        now=now,
    )
    refreshed_platform_events = _refresh_platform_history_events(platform_events, active_platform_events)
    events = merge_realtime_events(result_events, refreshed_platform_events, active_platform_events)
    active_alert_counts = _count_active_alerts_by_camera(active_platform_events)
    channels = _refresh_channel_projection_state(
        channels,
        focus_camera_id=focus.camera_id,
        recent_events=events,
        active_alert_counts=active_alert_counts,
    )
    projection = read_realtime_projection_revision(
        dropped_message_count=get_realtime_event_hub().dropped_message_count(
            user_id=user_id,
        ),
    )
    return RealtimeDashboardSnapshotRead(
        channels=channels,
        focus=focus,
        events=events,
        media=media,
        publication_policy=publication_policy,
        projection_revision=projection.revision,
        dropped_message_count=projection.dropped_message_count,
        server_time=now,
        ws_ticket=issue_ws_ticket(user_id=user_id),
    )


def _load_dashboard_context(
    db: Session,
) -> tuple[
    list[Camera],
    dict[int, CameraResultStatusRead],
    dict[int, StreamSession],
    dict[int, ResolvedStreamAnalysisBinding],
    dict[int, dict[str, object]],
    list[RealtimeEventRead],
    list[RealtimeEventRead],
]:
    cameras = list_cameras(db)
    camera_ids = [camera.id for camera in cameras]
    active_sessions_by_camera: dict[int, StreamSession] = {}
    for stream_session in list_active_stream_sessions(db, camera_ids=camera_ids):
        if stream_session.camera_id not in active_sessions_by_camera:
            active_sessions_by_camera[stream_session.camera_id] = stream_session
    analysis_bindings_by_session_id = resolve_stream_analysis_bindings(
        db,
        stream_sessions=active_sessions_by_camera.values(),
    )
    result_version_ids_by_camera = {
        camera_id: (
            None
            if active_session.id not in analysis_bindings_by_session_id
            else analysis_bindings_by_session_id[int(active_session.id)].active_result_version_id
        )
        for camera_id, active_session in active_sessions_by_camera.items()
    }
    runtime_manager = get_ingestion_runtime_manager()
    result_snapshots = {
        camera_id: runtime_manager.get_result_snapshot(camera_id)
        for camera_id in camera_ids
    }
    result_statuses = {
        item.camera_id: item
        for item in list_camera_result_statuses(
            db,
            camera_ids,
            result_snapshots,
            result_version_ids_by_camera=result_version_ids_by_camera,
        )
    }
    recording_statuses = _load_recording_statuses(
        db,
        camera_ids=camera_ids,
    )
    event_limit = get_settings().realtime_event_limit
    result_events = _list_recent_result_events(db, camera_ids=camera_ids, limit=event_limit)
    platform_events = _list_recent_platform_events(db, camera_ids=camera_ids, limit=event_limit)
    return (
        cameras,
        result_statuses,
        active_sessions_by_camera,
        analysis_bindings_by_session_id,
        recording_statuses,
        result_events,
        platform_events,
    )


def _load_recording_statuses(
    db: Session,
    *,
    camera_ids: list[int],
) -> dict[int, dict[str, object]]:
    return list_camera_recording_statuses(db, camera_ids)


def resolve_focus_state(
    db: Session,
    *,
    user_id: int,
    channels: list[RealtimeChannelSummaryRead],
    result_statuses: dict[int, CameraResultStatusRead],
    recent_events: list[RealtimeEventRead],
    now: datetime,
) -> RealtimeFocusStateRead:
    preference = db.get(RealtimeOperatorPreference, user_id)
    mode = "auto_follow" if preference is None else preference.focus_mode
    auto_follow_enabled = True if preference is None else preference.auto_follow_enabled
    camera_ids = {channel.camera_id for channel in channels}
    fallback_camera_id = channels[0].camera_id if channels else None
    channels_by_camera = {channel.camera_id: channel for channel in channels}
    locked_camera_id = None if preference is None else preference.locked_camera_id
    manual_camera_id = None if preference is None else preference.last_manual_camera_id
    if manual_camera_id not in camera_ids:
        manual_camera_id = None

    current_camera_id = locked_camera_id if locked_camera_id in camera_ids else None
    if current_camera_id is None and manual_camera_id is not None:
        current_camera_id = manual_camera_id
    if current_camera_id is None:
        current_camera_id = fallback_camera_id

    transition = resolve_focus_transition(
        policy=FocusPolicy(minimum_dwell_seconds=8, manual_cooldown_seconds=10),
        mode=mode,
        current=_build_current_focus_candidate(
            current_camera_id=current_camera_id,
            channels_by_camera=channels_by_camera,
            recent_events=recent_events,
            result_statuses=result_statuses,
        ),
        incoming=_build_focus_candidate(
            recent_events,
            channels_by_camera=channels_by_camera,
        ),
        manual_camera_id=manual_camera_id,
        last_switched_at=(
            None if preference is None or preference.last_focus_changed_at is None else _normalize_utc(preference.last_focus_changed_at)
        ),
        last_manual_at=(
            None if preference is None or preference.last_manual_override_at is None else _normalize_utc(preference.last_manual_override_at)
        ),
        auto_follow_enabled=auto_follow_enabled,
        now=now,
    )

    resolved_camera_id = transition.camera_id if transition.camera_id in camera_ids else fallback_camera_id
    if channels and resolved_camera_id is None:
        resolved_camera_id = fallback_camera_id

    _persist_effective_focus_state(
        db,
        preference=preference,
        user_id=user_id,
        mode=mode,
        auto_follow_enabled=auto_follow_enabled,
        current_camera_id=resolved_camera_id,
        manual_camera_id=manual_camera_id,
        switched_at=now,
    )

    return RealtimeFocusStateRead(
        mode=mode,
        camera_id=resolved_camera_id,
        locked_camera_id=transition.locked_camera_id,
        return_camera_id=transition.return_camera_id,
        auto_follow_enabled=auto_follow_enabled,
        last_switch_reason=transition.last_switch_reason,
        cooldown_active=transition.cooldown_active,
    )


def build_channel_summaries(
    db: Session,
    *,
    cameras: list[Camera],
    result_statuses: dict[int, CameraResultStatusRead],
    recording_statuses: dict[int, dict[str, object]],
    active_sessions_by_camera: dict[int, StreamSession],
    analysis_bindings_by_session_id: dict[int, ResolvedStreamAnalysisBinding],
    focus_camera_id: int | None,
    recent_events: list[RealtimeEventRead],
    active_alert_counts: dict[int, int] | None = None,
    now: datetime,
) -> list[RealtimeChannelSummaryRead]:
    result_version_ids_by_camera = {
        camera_id: (
            None
            if int(active_session.id) not in analysis_bindings_by_session_id
            else analysis_bindings_by_session_id[int(active_session.id)].active_result_version_id
        )
        for camera_id, active_session in active_sessions_by_camera.items()
    }
    latest_frame_summaries = list_camera_latest_frame_summaries(
        db,
        [camera.id for camera in cameras],
        result_version_ids_by_camera=result_version_ids_by_camera,
    )
    focus_recommended_cameras = {
        event.camera_id
        for event in recent_events
        if event.camera_id is not None and event.focus_recommended
    }

    # Phase 9: batch query event counts per camera
    from apps.api.db.models.events import RegionRule as _RegionRule
    from apps.api.db.models.events import TrackEvent as _TrackEvent

    camera_ids = [camera.id for camera in cameras]
    event_counts_by_camera: dict[int, tuple[int, dict[str, int] | None]] = {
        cid: (0, None) for cid in camera_ids
    }
    if camera_ids:
        auto_rule_rows = db.execute(
            select(_RegionRule.camera_id, _RegionRule.id)
            .where(
                _RegionRule.camera_id.in_(camera_ids),
                _RegionRule.name == "__behavior_auto__",
            )
        ).all()
        auto_rule_ids_by_camera: dict[int, set[int]] = {}
        for _cam_id, _rule_id in auto_rule_rows:
            auto_rule_ids_by_camera.setdefault(int(_cam_id), set()).add(int(_rule_id))
        config_rule_rows = db.scalars(
            select(_RegionRule).where(_RegionRule.camera_id.in_(camera_ids))
        ).all()
        for _rule in config_rule_rows:
            _config = _rule.config if isinstance(_rule.config, dict) else {}
            if _config.get("auto_generated") is True:
                auto_rule_ids_by_camera.setdefault(int(_rule.camera_id), set()).add(int(_rule.id))

        event_filters = [
            _TrackEvent.camera_id.in_(camera_ids),
            _TrackEvent.event_type.in_(OPERATIONAL_EVENT_TYPES),
        ]
        auto_rule_ids = [
            rule_id
            for rule_ids in auto_rule_ids_by_camera.values()
            for rule_id in rule_ids
        ]
        if auto_rule_ids:
            event_filters.append(_TrackEvent.rule_id.not_in(auto_rule_ids))
        active_session_ids = [
            int(session.id)
            for session in active_sessions_by_camera.values()
            if session.id is not None
        ]
        if active_session_ids:
            event_filters.append(_TrackEvent.stream_session_id.in_(active_session_ids))
        active_result_version_ids = [
            int(version_id)
            for version_id in result_version_ids_by_camera.values()
            if version_id is not None
        ]
        if active_result_version_ids:
            event_filters.append(_TrackEvent.analysis_result_version_id.in_(active_result_version_ids))

        _event_rows = db.execute(
            select(
                _TrackEvent.camera_id,
                _TrackEvent.event_type,
                func.count(_TrackEvent.id),
            )
            .where(*event_filters)
            .group_by(_TrackEvent.camera_id, _TrackEvent.event_type)
        ).all()
        _breakdown_by_camera: dict[int, dict[str, int]] = {}
        for _cam_id, _evt_type, _count in _event_rows:
            _breakdown_by_camera.setdefault(int(_cam_id), {})[str(_evt_type)] = int(_count)
        for _cam_id, _breakdown in _breakdown_by_camera.items():
            event_counts_by_camera[_cam_id] = (sum(_breakdown.values()), _breakdown)

    summaries: list[RealtimeChannelSummaryRead] = []
    for camera in cameras:
        active_session = active_sessions_by_camera.get(camera.id)
        analysis_binding = (
            None
            if active_session is None
            else analysis_bindings_by_session_id.get(int(active_session.id))
        )
        result_status = result_statuses.get(camera.id)
        recording_status = recording_statuses[camera.id]
        latest_frame_summary = latest_frame_summaries.get(
            camera.id,
            {
                "latest_detection_count": 0,
                "latest_track_count": 0,
            },
        )
        anchor_at = (
            result_status.latest_frame_timestamp
            if result_status is not None and result_status.latest_frame_timestamp is not None
            else recording_status.get("last_finalized_at")
        )
        latest_error = _coalesce_error(
            camera.last_error,
            result_status.latest_error if result_status is not None else None,
            recording_status.get("latest_error"),
        )
        analysis_state = "stopped" if analysis_binding is None else analysis_binding.analysis_state
        overlay_status, overlay_status_reason = _resolve_overlay_status(
            db,
            camera_id=camera.id,
            active_session=active_session,
            analysis_binding=analysis_binding,
            now=now,
        )
        summaries.append(
            RealtimeChannelSummaryRead(
                camera_id=camera.id,
                camera_slug=camera.slug,
                display_name=camera.name,
                active_stream_session_id=None if active_session is None else active_session.id,
                stream_status="idle" if active_session is None else active_session.status,
                recording_health=str(recording_status["health_state"]),
                result_freshness=_result_freshness(result_status, now=now),
                alert_count=0 if active_alert_counts is None else active_alert_counts.get(camera.id, 0),
                latest_detection_count=int(latest_frame_summary["latest_detection_count"]),
                latest_track_count=int(latest_frame_summary["latest_track_count"]),
                latest_event_count=event_counts_by_camera.get(camera.id, (0, None))[0],
                latest_event_breakdown=event_counts_by_camera.get(camera.id, (0, None))[1],
                focus_recommended=camera.id in focus_recommended_cameras,
                latest_error=latest_error,
                analysis_state=analysis_state,
                overlay_status=overlay_status,
                overlay_status_reason=overlay_status_reason,
                analysis_origin=None if analysis_binding is None else analysis_binding.analysis_origin,
                active_result_version_id=None
                if analysis_binding is None
                else analysis_binding.active_result_version_id,
                active_analysis_job_id=None
                if analysis_binding is None
                else analysis_binding.active_analysis_job_id,
                analysis_failure_stage=None
                if analysis_binding is None
                else analysis_binding.analysis_failure_stage,
                analysis_failure_reason=None
                if analysis_binding is None
                else analysis_binding.analysis_failure_reason,
                history_handoff_url=build_history_handoff(camera.id, anchor_at=anchor_at),
                video_url=f"/api/v1/demo/videos/{camera.slug}.mp4",
                focused=camera.id == focus_camera_id,
            )
        )
    return summaries


def build_media_descriptors(
    *,
    db: Session,
    user_id: int,
    channels: list[RealtimeChannelSummaryRead],
    focus_camera_id: int | None,
    publication_policy: PublicationPolicy,
    eager_secondary_limit: int,
    ttl_seconds: int,
    now: datetime,
) -> list[RealtimeMediaDescriptorRead]:
    media_provider = get_realtime_media_provider()
    published_camera_ids = resolve_published_camera_ids(
        ordered_camera_ids=[channel.camera_id for channel in channels],
        focus_camera_id=focus_camera_id,
        publication_policy=publication_policy,
        eager_secondary_limit=eager_secondary_limit,
    )
    descriptors: list[RealtimeMediaDescriptorRead] = []
    for channel in channels:
        profile = "primary" if channel.camera_id == focus_camera_id else "tile"
        status = "unavailable"
        latest_segment_end = None
        if channel.active_stream_session_id is not None:
            # Skip expensive HLS materialization when the frontend uses direct MP4 video_url
            if channel.video_url:
                status = "ready"
                latest_segment_end = now
            else:
                should_materialize = channel.camera_id in published_camera_ids
                if not should_materialize:
                    status = "standby"
                else:
                    try:
                        media_state = _describe_realtime_media_state(
                            media_provider,
                            db,
                            camera_id=channel.camera_id,
                            camera_slug=channel.camera_slug,
                            stream_session_id=channel.active_stream_session_id,
                            profile=profile,
                        )
                    except Exception as exc:
                        LOGGER.exception(
                            "Failed to refresh realtime media for camera %s stream session %s: %s",
                            channel.camera_id,
                            channel.active_stream_session_id,
                            exc,
                        )
                        status = "degraded"
                    else:
                        status = media_state.profiles[profile].status
                        latest_segment_end = media_state.latest_segment_end
        descriptors.append(
            RealtimeMediaDescriptorRead(
                camera_id=channel.camera_id,
                profile=profile,
                playlist_url=(
                    f"/api/v1/realtime/media/cameras/{channel.camera_id}/{profile}/index.m3u8"
                    f"?ticket={issue_media_ticket(user_id=user_id, camera_id=channel.camera_id, profile=profile, stream_session_id=channel.active_stream_session_id)}"
                ),
                expires_at=now + timedelta(seconds=ttl_seconds),
                latency_class="live-window",
                status=status,
                latest_segment_end=latest_segment_end,
            )
        )
    return descriptors


def _describe_realtime_media_state(
    media_provider: object,
    db: Session,
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int | None,
    profile: str,
):
    describe = getattr(media_provider, "describe", None)
    if callable(describe):
        return describe(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )
    return media_provider.materialize(
        db,
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile=profile,
    )


def _platform_event_signature(
    *,
    camera_id: int | None,
    stream_session_id: int | None,
    event_type: str,
    title: str,
    detail: str | None,
) -> str:
    return hashlib.sha256(
        json.dumps(
            {
                "camera_id": camera_id,
                "stream_session_id": stream_session_id,
                "event_type": event_type,
                "title": title,
                "detail": detail,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _platform_candidate_signature(
    candidate: _PlatformRuntimeEventCandidate,
) -> str:
    return _platform_event_signature(
        camera_id=candidate.camera_id,
        stream_session_id=candidate.stream_session_id,
        event_type=candidate.event_type,
        title=candidate.title,
        detail=candidate.detail,
    )


def _platform_row_to_realtime_event(row: PlatformRuntimeEvent) -> RealtimeEventRead:
    return RealtimeEventRead(
        event_id=f"platform-{row.id}",
        camera_id=row.camera_id,
        event_type=row.event_type,
        source_kind="platform",
        severity=row.severity,
        occurred_at=_normalize_utc(row.occurred_at),
        title=row.title,
        detail=row.detail,
        focus_recommended=row.focus_recommended,
        focus_reason=row.focus_reason,
    )


def _platform_state_to_realtime_event(row: PlatformRuntimeEventState) -> RealtimeEventRead:
    return RealtimeEventRead(
        event_id=f"platform-{row.latest_event_id}",
        camera_id=row.camera_id,
        event_type=row.event_type,
        source_kind="platform",
        severity=row.severity,
        occurred_at=_normalize_utc(row.last_observed_at),
        title=row.title,
        detail=row.detail,
        focus_recommended=row.focus_recommended,
        focus_reason=row.focus_reason,
    )


def _append_error_detail(detail: str, error: str | None) -> str:
    resolved_error = _coalesce_error(error)
    if resolved_error is None:
        return detail
    return f"{detail} Last error: {resolved_error}."


def _build_device_runtime_event_candidate(
    *,
    camera: Camera,
    channel: RealtimeChannelSummaryRead,
    active_session: StreamSession | None,
) -> _PlatformRuntimeEventCandidate | None:
    stream_status = channel.stream_status.lower()
    camera_status = camera.status.lower()
    health_state = None if active_session is None else active_session.health_state.lower()
    last_error = _coalesce_error(
        None if active_session is None else active_session.last_error,
        camera.last_error,
    )

    if (
        stream_status in {"offline", "failed", "stopped"}
        or camera_status in {"offline", "failed", "stopped"}
        or health_state in {"offline", "failed"}
    ):
        return _PlatformRuntimeEventCandidate(
            camera_id=camera.id,
            stream_session_id=None if active_session is None else active_session.id,
            event_type="device_offline",
            severity="critical",
            title=f"{channel.display_name} device offline",
            detail=_append_error_detail(
                f"{channel.display_name} stream is offline (status: {channel.stream_status}).",
                last_error,
            ),
        )

    if active_session is None:
        return None

    if stream_status not in {"running", "healthy"} or health_state not in {None, "healthy", "running"}:
        return _PlatformRuntimeEventCandidate(
            camera_id=camera.id,
            stream_session_id=active_session.id,
            event_type="device_unhealthy",
            severity="warning",
            title=f"{channel.display_name} device unhealthy",
            detail=_append_error_detail(
                f"{channel.display_name} stream health is degraded (status: {channel.stream_status}; health: {active_session.health_state}).",
                last_error,
            ),
        )

    return None


def _build_recorder_runtime_event_candidate(
    *,
    channel: RealtimeChannelSummaryRead,
    recording_status: dict[str, object],
) -> _PlatformRuntimeEventCandidate | None:
    if channel.active_stream_session_id is None:
        return None

    recording_health = str(recording_status["health_state"]).lower()
    latest_error = None if recording_status.get("latest_error") is None else str(recording_status["latest_error"])
    if recording_health == "stale":
        last_finalized_at = recording_status.get("last_finalized_at")
        detail = f"No recent finalized recording is available for {channel.display_name}."
        if isinstance(last_finalized_at, datetime):
            detail = (
                f"No recent finalized recording is available for {channel.display_name} "
                f"(last finalized at {_isoformat_z(last_finalized_at)})."
            )
        return _PlatformRuntimeEventCandidate(
            camera_id=channel.camera_id,
            stream_session_id=channel.active_stream_session_id,
            event_type="recorder_stale",
            severity="warning",
            title=f"{channel.display_name} recorder stale",
            detail=_append_error_detail(detail, latest_error),
        )

    if recording_health not in {"degraded", "failed"}:
        return None

    latest_segment_status = recording_status.get("latest_segment_status")
    latest_integrity_flag = recording_status.get("latest_integrity_flag")
    severity = "critical" if latest_segment_status == "failed" or latest_integrity_flag in {
        "corrupt",
        "missing_file",
    } else "warning"
    detail = (
        f"Recorder output is degraded for {channel.display_name} "
        f"(segment status: {latest_segment_status}; integrity: {latest_integrity_flag})."
    )
    return _PlatformRuntimeEventCandidate(
        camera_id=channel.camera_id,
        stream_session_id=channel.active_stream_session_id,
        event_type="recorder_degraded",
        severity=severity,
        title=f"{channel.display_name} recorder degraded",
        detail=_append_error_detail(detail, latest_error),
    )


def _build_result_runtime_event_candidates(
    *,
    channel: RealtimeChannelSummaryRead,
    result_status: CameraResultStatusRead | None,
) -> list[_PlatformRuntimeEventCandidate]:
    if channel.active_stream_session_id is None or result_status is None:
        return []

    candidates: list[_PlatformRuntimeEventCandidate] = []
    latest_error = _coalesce_error(result_status.latest_error)
    if result_status.replay_state.lower() == "degraded" or latest_error is not None:
        detail = f"Realtime result ingest is degraded for {channel.display_name}."
        if result_status.replay_state:
            detail = (
                f"Realtime result ingest is degraded for {channel.display_name} "
                f"(state: {result_status.replay_state})."
            )
        candidates.append(
            _PlatformRuntimeEventCandidate(
                camera_id=channel.camera_id,
                stream_session_id=channel.active_stream_session_id,
                event_type="result_ingest_degraded",
                severity="warning",
                title=f"{channel.display_name} result ingest degraded",
                detail=_append_error_detail(detail, latest_error),
            )
        )

    freshness = channel.result_freshness.lower()
    if freshness == "missing":
        candidates.append(
            _PlatformRuntimeEventCandidate(
                camera_id=channel.camera_id,
                stream_session_id=channel.active_stream_session_id,
                event_type="result_freshness_missing",
                severity="warning",
                title=f"{channel.display_name} result freshness missing",
                detail=f"No realtime result frames are available for {channel.display_name}.",
            )
        )
    elif freshness == "stale":
        detail = f"Realtime result frames for {channel.display_name} are stale."
        if result_status.latest_frame_timestamp is not None:
            detail = (
                f"Realtime result frames for {channel.display_name} are stale "
                f"(last frame at {_isoformat_z(result_status.latest_frame_timestamp)})."
            )
        candidates.append(
            _PlatformRuntimeEventCandidate(
                camera_id=channel.camera_id,
                stream_session_id=channel.active_stream_session_id,
                event_type="result_freshness_stale",
                severity="warning",
                title=f"{channel.display_name} result freshness stale",
                detail=detail,
            )
        )

    if result_status.latest_alignment_warning_count > 0:
        candidates.append(
            _PlatformRuntimeEventCandidate(
                camera_id=channel.camera_id,
                stream_session_id=channel.active_stream_session_id,
                event_type="alignment_warning",
                severity="warning",
                title=f"{channel.display_name} alignment warnings present",
                detail=(
                    f"{result_status.latest_alignment_warning_count} alignment warnings are recorded for "
                    f"{channel.display_name}."
                ),
            )
        )

    return candidates


def _build_media_runtime_event_candidates(
    *,
    channels: list[RealtimeChannelSummaryRead],
    media: list[RealtimeMediaDescriptorRead],
) -> list[_PlatformRuntimeEventCandidate]:
    channels_by_camera = {channel.camera_id: channel for channel in channels}
    candidates: list[_PlatformRuntimeEventCandidate] = []
    for descriptor in media:
        if descriptor.status == "ready":
            continue

        channel = channels_by_camera.get(descriptor.camera_id)
        if channel is None or channel.active_stream_session_id is None:
            continue

        severity = "critical" if descriptor.status == "degraded" else "warning"
        candidates.append(
            _PlatformRuntimeEventCandidate(
                camera_id=descriptor.camera_id,
                stream_session_id=channel.active_stream_session_id,
                event_type="realtime_media_unavailable",
                severity=severity,
                title=f"{channel.display_name} realtime media {descriptor.status}",
                detail=(
                    f"{descriptor.profile} media is {descriptor.status} for "
                    f"{channel.display_name} (stream status: {channel.stream_status})."
                ),
            )
        )

    return candidates


def _load_relevant_platform_runtime_states(
    db: Session,
    *,
    camera_ids: list[int],
) -> dict[str, PlatformRuntimeEventState]:
    if camera_ids:
        platform_filter = or_(
            PlatformRuntimeEventState.camera_id.in_(camera_ids),
            PlatformRuntimeEventState.camera_id.is_(None),
        )
    else:
        platform_filter = PlatformRuntimeEventState.camera_id.is_(None)

    rows = db.scalars(
        select(PlatformRuntimeEventState)
        .where(platform_filter)
        .order_by(desc(PlatformRuntimeEventState.last_observed_at), desc(PlatformRuntimeEventState.id))
    ).all()

    rows_by_signature: dict[str, PlatformRuntimeEventState] = {}
    for row in rows:
        signature = row.signature_key
        if signature not in rows_by_signature:
            rows_by_signature[signature] = row
    return rows_by_signature


def _load_platform_runtime_state_by_signature(
    db: Session,
    *,
    signature_key: str,
) -> PlatformRuntimeEventState | None:
    return db.scalar(
        select(PlatformRuntimeEventState).where(PlatformRuntimeEventState.signature_key == signature_key)
    )


def _activate_platform_runtime_event_candidate(
    db: Session,
    *,
    candidate: _PlatformRuntimeEventCandidate,
    occurred_at: datetime,
) -> tuple[PlatformRuntimeEventState, bool]:
    signature_key = _platform_candidate_signature(candidate)
    event_row = PlatformRuntimeEvent(
        camera_id=candidate.camera_id,
        stream_session_id=candidate.stream_session_id,
        event_type=candidate.event_type,
        source_kind="platform",
        severity=candidate.severity,
        title=candidate.title,
        detail=candidate.detail,
        signature_key=signature_key,
        focus_recommended=candidate.focus_recommended,
        focus_reason=candidate.focus_reason,
        occurred_at=occurred_at,
    )
    try:
        with db.begin_nested():
            db.add(event_row)
            db.flush()
            state_row = PlatformRuntimeEventState(
                camera_id=candidate.camera_id,
                stream_session_id=candidate.stream_session_id,
                latest_event_id=event_row.id,
                event_type=candidate.event_type,
                source_kind="platform",
                severity=candidate.severity,
                title=candidate.title,
                detail=candidate.detail,
                signature_key=signature_key,
                focus_recommended=candidate.focus_recommended,
                focus_reason=candidate.focus_reason,
                first_occurred_at=occurred_at,
                last_observed_at=occurred_at,
            )
            db.add(state_row)
            db.flush()
    except IntegrityError:
        existing_state = _load_platform_runtime_state_by_signature(db, signature_key=signature_key)
        if existing_state is None:
            raise
        return existing_state, False

    return state_row, True


def _collect_platform_runtime_event_candidates(
    *,
    cameras: list[Camera],
    channels: list[RealtimeChannelSummaryRead],
    result_statuses: dict[int, CameraResultStatusRead],
    recording_statuses: dict[int, dict[str, object]],
    active_sessions_by_camera: dict[int, StreamSession],
    media: list[RealtimeMediaDescriptorRead] | None,
) -> list[_PlatformRuntimeEventCandidate]:
    """Pure helper: collect & dedupe candidates from dashboard context."""

    channels_by_camera = {channel.camera_id: channel for channel in channels}
    candidates: list[_PlatformRuntimeEventCandidate] = []
    for camera in cameras:
        channel = channels_by_camera.get(camera.id)
        if channel is None:
            continue

        active_session = active_sessions_by_camera.get(camera.id)
        device_candidate = _build_device_runtime_event_candidate(
            camera=camera,
            channel=channel,
            active_session=active_session,
        )
        if device_candidate is not None:
            candidates.append(device_candidate)

        recorder_candidate = _build_recorder_runtime_event_candidate(
            channel=channel,
            recording_status=recording_statuses[camera.id],
        )
        if recorder_candidate is not None:
            candidates.append(recorder_candidate)

        candidates.extend(
            _build_result_runtime_event_candidates(
                channel=channel,
                result_status=result_statuses.get(camera.id),
            )
        )

    if media is not None:
        candidates.extend(
            _build_media_runtime_event_candidates(
                channels=channels,
                media=media,
            )
        )

    deduped: list[_PlatformRuntimeEventCandidate] = []
    seen: set[str] = set()
    for candidate in candidates:
        signature = _platform_candidate_signature(candidate)
        if signature in seen:
            continue
        seen.add(signature)
        deduped.append(candidate)
    return deduped


def _pending_event_id(signature_key: str) -> str:
    """Stable transient event id used before the reconciler persists a row."""

    return f"platform-pending-{signature_key[:16]}"


def _candidate_to_pending_realtime_event(
    candidate: _PlatformRuntimeEventCandidate,
    *,
    occurred_at: datetime,
) -> RealtimeEventRead:
    signature_key = _platform_candidate_signature(candidate)
    return RealtimeEventRead(
        event_id=_pending_event_id(signature_key),
        camera_id=candidate.camera_id,
        event_type=candidate.event_type,
        source_kind="platform",
        severity=candidate.severity,
        occurred_at=_normalize_utc(occurred_at),
        title=candidate.title,
        detail=candidate.detail,
        focus_recommended=candidate.focus_recommended,
        focus_reason=candidate.focus_reason,
    )


def build_platform_runtime_events(
    *,
    db: Session,
    cameras: list[Camera],
    channels: list[RealtimeChannelSummaryRead],
    result_statuses: dict[int, CameraResultStatusRead],
    recording_statuses: dict[int, dict[str, object]],
    active_sessions_by_camera: dict[int, StreamSession],
    media: list[RealtimeMediaDescriptorRead],
    now: datetime,
) -> list[RealtimeEventRead]:
    """Pure-read view: emit realtime events from persisted state + pending rows.

    This function is read-only. Persistence (INSERT / UPDATE / DELETE of
    ``PlatformRuntimeEventState`` rows) lives in
    :func:`reconcile_platform_runtime_events` and is driven by the dedicated
    reconciler thread. New candidates not yet persisted are emitted with a
    transient ``platform-pending-<signature>`` event id; they flip to a stable
    ``platform-<id>`` on the next reconciler tick (typically within ~200ms via
    :meth:`PlatformEventStateReconciler.request`).
    """

    deduped = _collect_platform_runtime_event_candidates(
        cameras=cameras,
        channels=channels,
        result_statuses=result_statuses,
        recording_statuses=recording_statuses,
        active_sessions_by_camera=active_sessions_by_camera,
        media=media,
    )
    camera_ids = [camera.id for camera in cameras]
    states_by_signature = _load_relevant_platform_runtime_states(
        db, camera_ids=camera_ids
    )
    events: list[RealtimeEventRead] = []
    for candidate in deduped:
        signature = _platform_candidate_signature(candidate)
        state_row = states_by_signature.get(signature)
        if state_row is not None:
            events.append(_platform_state_to_realtime_event(state_row))
        else:
            events.append(
                _candidate_to_pending_realtime_event(candidate, occurred_at=now)
            )
    return events


def reconcile_platform_runtime_events(db: Session) -> None:
    """Write path: INSERT / UPDATE / DELETE ``PlatformRuntimeEventState`` rows.

    Invoked by the :class:`PlatformEventStateReconciler` background thread.
    The reconciler is self-contained: it loads its own dashboard context and
    computes candidates (excluding media-unavailable events, which are
    transient-only in the view path to avoid running the per-user media
    provider off the request path).
    """

    now = datetime.now(UTC)
    (
        cameras,
        result_statuses,
        active_sessions_by_camera,
        _analysis_bindings_by_session_id,
        recording_statuses,
        _result_events,
        _platform_events,
    ) = _load_dashboard_context(db)
    channels = build_channel_summaries(
        db,
        cameras=cameras,
        result_statuses=result_statuses,
        recording_statuses=recording_statuses,
        active_sessions_by_camera=active_sessions_by_camera,
        analysis_bindings_by_session_id=_analysis_bindings_by_session_id,
        focus_camera_id=None,
        recent_events=[],
        active_alert_counts={},
        now=now,
    )
    candidates = _collect_platform_runtime_event_candidates(
        cameras=cameras,
        channels=channels,
        result_statuses=result_statuses,
        recording_statuses=recording_statuses,
        active_sessions_by_camera=active_sessions_by_camera,
        media=None,  # media-unavailable remains view-transient (no state row)
    )
    camera_ids = [camera.id for camera in cameras]
    states_by_signature = _load_relevant_platform_runtime_states(
        db, camera_ids=camera_ids
    )
    active_by_signature: dict[str, PlatformRuntimeEventState] = {}
    states_changed = False
    for candidate in candidates:
        signature = _platform_candidate_signature(candidate)
        existing = states_by_signature.get(signature)
        if existing is not None:
            if (
                existing.severity != candidate.severity
                or existing.focus_recommended != candidate.focus_recommended
                or existing.focus_reason != candidate.focus_reason
                or existing.last_observed_at != now
            ):
                existing.severity = candidate.severity
                existing.focus_recommended = candidate.focus_recommended
                existing.focus_reason = candidate.focus_reason
                existing.last_observed_at = now
                db.add(existing)
                states_changed = True
            active_by_signature[signature] = existing
            continue

        state_row, was_added = _activate_platform_runtime_event_candidate(
            db,
            candidate=candidate,
            occurred_at=now,
        )
        if not was_added and state_row.last_observed_at != now:
            state_row.last_observed_at = now
            db.add(state_row)
        active_by_signature[signature] = state_row
        states_changed = True

    for signature, state_row in states_by_signature.items():
        if signature in active_by_signature:
            continue
        # Only delete rows for event types we manage here. Media-unavailable
        # state rows may have been written by legacy (pre-A2) code paths; do
        # not remove them unless we know the type is managed.
        if state_row.event_type == "realtime_media_unavailable":
            continue
        db.delete(state_row)
        states_changed = True

    if states_changed:
        db.commit()


def merge_realtime_events(*event_groups: list[RealtimeEventRead]) -> list[RealtimeEventRead]:
    event_limit = get_settings().realtime_event_limit
    if event_limit <= 0:
        return []

    ordered_groups = [
        sorted(
            group,
            key=lambda event: (event.occurred_at, event.event_id),
            reverse=True,
        )
        for group in event_groups
    ]
    merged: list[RealtimeEventRead] = []
    seen_event_ids: set[str] = set()
    group_offsets = [0] * len(ordered_groups)

    # Seed one event per group first so current active platform conditions and
    # recent result/history items both remain visible under a capped window.
    for index, group in enumerate(ordered_groups):
        if len(merged) >= event_limit:
            break
        if not group:
            continue

        while group_offsets[index] < len(group):
            item = group[group_offsets[index]]
            group_offsets[index] += 1
            if item.event_id in seen_event_ids:
                continue
            seen_event_ids.add(item.event_id)
            merged.append(item)
            break

    while len(merged) < event_limit:
        added_in_round = False
        for index, group in enumerate(ordered_groups):
            if len(merged) >= event_limit:
                break
            if group_offsets[index] >= len(group):
                continue
            while group_offsets[index] < len(group):
                item = group[group_offsets[index]]
                group_offsets[index] += 1
                if item.event_id in seen_event_ids:
                    continue
                seen_event_ids.add(item.event_id)
                merged.append(item)
                added_in_round = True
                break
        if not added_in_round:
            break
    return merged


def _count_active_alerts_by_camera(events: Iterable[RealtimeEventRead]) -> dict[int, int]:
    counts: dict[int, int] = {}
    for event in events:
        if event.camera_id is None or event.source_kind != "platform" or event.severity == "info":
            continue
        counts[event.camera_id] = counts.get(event.camera_id, 0) + 1
    return counts


def combine_realtime_events_by_recency(*event_groups: list[RealtimeEventRead]) -> list[RealtimeEventRead]:
    event_limit = get_settings().realtime_event_limit
    combined: list[RealtimeEventRead] = []
    seen_event_ids: set[str] = set()
    for group in event_groups:
        for item in group:
            if item.event_id in seen_event_ids:
                continue
            seen_event_ids.add(item.event_id)
            combined.append(item)

    combined.sort(key=lambda event: (event.occurred_at, event.event_id), reverse=True)
    return combined[:event_limit]


def _normalize_result_event_severity(event: dict[str, object]) -> str:
    severity = str(event.get("severity", "info"))
    if severity not in REALTIME_EVENT_SEVERITIES:
        return "info"
    return severity


def _list_recent_result_events(
    db: Session,
    *,
    camera_ids: list[int],
    limit: int,
) -> list[RealtimeEventRead]:
    if not camera_ids or limit <= 0:
        return []

    events: list[RealtimeEventRead] = []
    frame_batch_size = max(limit, 10)
    cursor_timestamp: datetime | None = None
    cursor_id: int | None = None

    while len(events) < limit:
        frame_filters = [
            FrameResult.camera_id.in_(camera_ids),
            func.json_array_length(FrameResult.raw_events) > 0,
        ]
        if cursor_timestamp is not None and cursor_id is not None:
            frame_filters.append(
                or_(
                    FrameResult.absolute_timestamp < cursor_timestamp,
                    and_(
                        FrameResult.absolute_timestamp == cursor_timestamp,
                        FrameResult.id < cursor_id,
                    ),
                )
            )

        frame_rows = db.scalars(
            select(FrameResult)
            .where(*frame_filters)
            .order_by(desc(FrameResult.absolute_timestamp), desc(FrameResult.id))
            .limit(frame_batch_size)
        ).all()
        if not frame_rows:
            break

        for frame_row in frame_rows:
            raw_events = frame_row.raw_events or []
            for index, event in enumerate(raw_events):
                if str(event.get("event_type", "")) in BEHAVIOR_EVENT_TYPES:
                    continue
                events.append(
                    RealtimeEventRead(
                        event_id=f"result-{frame_row.id}-{index}",
                        camera_id=frame_row.camera_id,
                        event_type=str(event.get("event_type", "result_event")),
                        source_kind="result",
                        severity=_normalize_result_event_severity(event),
                        occurred_at=_normalize_utc(frame_row.absolute_timestamp),
                        title=str(event.get("title") or event.get("event_type") or "Result event"),
                        detail=None if event.get("detail") is None else str(event["detail"]),
                        focus_recommended=bool(event.get("focus_recommended", False)),
                        focus_reason=None if event.get("focus_reason") is None else str(event["focus_reason"]),
                    )
                )
                if len(events) >= limit:
                    break
            if len(events) >= limit:
                break

        if len(frame_rows) < frame_batch_size:
            break
        cursor_timestamp = frame_rows[-1].absolute_timestamp
        cursor_id = frame_rows[-1].id

    events.sort(key=lambda item: (item.occurred_at, item.event_id), reverse=True)
    return events[:limit]


def _list_recent_platform_events(
    db: Session,
    *,
    camera_ids: list[int],
    limit: int,
) -> list[RealtimeEventRead]:
    if limit <= 0:
        return []

    if camera_ids:
        platform_filter = or_(
            PlatformRuntimeEvent.camera_id.in_(camera_ids),
            PlatformRuntimeEvent.camera_id.is_(None),
        )
    else:
        platform_filter = PlatformRuntimeEvent.camera_id.is_(None)

    platform_rows = db.scalars(
        select(PlatformRuntimeEvent)
        .where(platform_filter)
        .order_by(desc(PlatformRuntimeEvent.occurred_at), desc(PlatformRuntimeEvent.id))
        .limit(limit)
    ).all()
    return [_platform_row_to_realtime_event(row) for row in platform_rows]


def list_recent_realtime_events(
    db: Session,
    *,
    camera_ids: list[int],
) -> list[RealtimeEventRead]:
    event_limit = get_settings().realtime_event_limit
    result_events = _list_recent_result_events(db, camera_ids=camera_ids, limit=event_limit)
    platform_events = _list_recent_platform_events(
        db,
        camera_ids=camera_ids,
        limit=event_limit,
    )
    return combine_realtime_events_by_recency(result_events, platform_events)


def update_focus_preference(
    db: Session,
    *,
    user_id: int,
    payload: RealtimeFocusUpdate,
) -> RealtimeFocusStateRead:
    if payload.camera_id is not None and db.get(Camera, payload.camera_id) is None:
        raise ValueError(f"Camera {payload.camera_id} does not exist")

    preference = db.get(RealtimeOperatorPreference, user_id)
    if preference is None:
        preference = RealtimeOperatorPreference(user_id=user_id, focus_mode=payload.mode)

    now = datetime.now(UTC)
    preference.focus_mode = payload.mode
    preference.auto_follow_enabled = payload.auto_follow_enabled
    if payload.camera_id is not None:
        preference.locked_camera_id = payload.camera_id
        preference.last_manual_camera_id = payload.camera_id
        preference.last_manual_override_at = now
        preference.last_focus_changed_at = now
    db.add(preference)
    db.commit()

    advance_realtime_projection_revision()
    # Nudge the reconciler so stable event ids are materialized before the
    # follow-up snapshot build sees platform-pending-* placeholders.
    from apps.api.realtime.event_state_reconciler import get_event_state_reconciler

    get_event_state_reconciler().request()
    snapshot = build_dashboard_snapshot(db, user_id)
    focus_state = snapshot.focus
    try:
        publish_focus_updated(user_id=user_id, focus=focus_state)
    except Exception:
        LOGGER.exception("Failed to publish realtime focus update for user %s", user_id)
    try:
        publish_dashboard_snapshot_refreshed(user_id=user_id, snapshot=snapshot)
    except Exception:
        LOGGER.exception("Failed to publish realtime dashboard refresh for user %s", user_id)
    return focus_state


def query_realtime_overlay(
    db: Session,
    *,
    camera_id: int,
    start: datetime,
    end: datetime,
) -> ResultOverlayRead:
    if db.get(Camera, camera_id) is None:
        raise ValueError(f"Camera {camera_id} does not exist")
    runtime_manager = get_ingestion_runtime_manager()
    translated_start = runtime_manager.translate_wall_clock_to_recording_timestamp(camera_id, start)
    translated_end = runtime_manager.translate_wall_clock_to_recording_timestamp(camera_id, end)
    resolved_start = translated_start or start
    resolved_end = translated_end or end
    active_stream_session = db.scalar(
        select(StreamSession)
        .where(
            StreamSession.camera_id == camera_id,
            StreamSession.stopped_at.is_(None),
        )
        .order_by(desc(StreamSession.started_at), desc(StreamSession.id))
    )
    if active_stream_session is not None:
        active_result_version_id = resolve_active_result_version_id_for_session(
            db,
            stream_session=active_stream_session,
        )
    else:
        active_result_version_id = None
    if active_stream_session is not None and active_result_version_id is not None:
        latest_available_timestamp = db.scalar(
            select(FrameResult.absolute_timestamp)
            .where(
                FrameResult.camera_id == camera_id,
                FrameResult.stream_session_id == active_stream_session.id,
                FrameResult.analysis_result_version_id == active_result_version_id,
            )
            .order_by(desc(FrameResult.absolute_timestamp), desc(FrameResult.id))
            .limit(1)
        )
        if latest_available_timestamp is not None:
            latest_available_timestamp = _normalize_utc(latest_available_timestamp)
            resolved_start = _normalize_utc(resolved_start)
            resolved_end = _normalize_utc(resolved_end)
            if resolved_end > latest_available_timestamp:
                window_span = resolved_end - resolved_start
                resolved_end = latest_available_timestamp
                resolved_start = resolved_end - window_span
    return query_camera_result_overlay(
        db,
        camera_id,
        start=resolved_start,
        end=resolved_end,
        result_version_id=active_result_version_id,
    )


def build_history_handoff(camera_id: int, *, anchor_at: datetime | None) -> str:
    resolved_anchor_at = datetime.now(UTC) if anchor_at is None else _normalize_utc(anchor_at)
    return f"/history?camera_id={camera_id}&anchor_at={_isoformat_z(resolved_anchor_at)}"


def materialize_realtime_media_profile(
    db: Session,
    *,
    camera_id: int,
    profile: str,
    stream_session_id: int | None,
    provider_kind: str | None = None,
) -> RealtimeHlsProfileState:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")
    try:
        media_state = get_realtime_media_provider().materialize(
            db,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session_id,
            profile=profile,
            provider_kind=provider_kind,
        )
    except OSError as error:
        raise RuntimeError(str(error)) from error

    profile_state = media_state.profiles.get(profile)
    if profile_state is None:
        raise ValueError(f"Realtime media is not ready for camera {camera_id} profile {profile}")
    if profile_state.status == "degraded":
        raise RuntimeError(profile_state.error or f"Realtime media is degraded for camera {camera_id} profile {profile}")
    if profile_state.status != "ready":
        raise ValueError(f"Realtime media is not ready for camera {camera_id} profile {profile}")
    try:
        exists = profile_state.playlist_path.exists() and profile_state.playlist_path.is_file()
    except OSError as error:
        raise RuntimeError(str(error)) from error
    if not exists:
        raise ValueError(f"Realtime media asset index.m3u8 does not exist")
    return profile_state


def resolve_realtime_media_asset(
    db: Session,
    *,
    camera_id: int,
    profile: str,
    stream_session_id: int | None,
    asset_name: str,
    provider_kind: str | None = None,
) -> Path:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")
    try:
        return get_realtime_media_provider().resolve_asset_path(
            db,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session_id,
            profile=profile,
            asset_name=asset_name,
            provider_kind=provider_kind,
        )
    except OSError as error:
        raise RuntimeError(str(error)) from error
