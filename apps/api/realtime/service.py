from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Iterable

from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.orm import Session

from apps.api.db.models import Camera, FrameResult, PlatformRuntimeEvent, RealtimeOperatorPreference, StreamSession
from apps.api.devices.runtime import get_ingestion_runtime_manager
from apps.api.devices.service import list_cameras, list_stream_sessions
from apps.api.recordings.service import get_camera_recording_status
from apps.api.results.schemas import CameraResultStatusRead, ResultOverlayRead
from apps.api.results.service import (
    list_camera_latest_frame_summaries,
    list_camera_result_statuses,
    query_camera_result_overlay,
)
from apps.api.realtime import REALTIME_EVENT_SEVERITIES
from apps.api.realtime.event_hub import publish_focus_updated
from apps.api.realtime.focus import FocusCandidate, FocusPolicy, resolve_focus_transition
from apps.api.realtime.media import RecordingSegmentHlsProvider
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


def build_dashboard_snapshot(db: Session, user_id: int) -> RealtimeDashboardSnapshotRead:
    now = datetime.now(UTC)
    cameras, result_statuses, active_sessions_by_camera, events = _load_dashboard_context(db)
    channels = build_channel_summaries(
        db,
        cameras=cameras,
        result_statuses=result_statuses,
        active_sessions_by_camera=active_sessions_by_camera,
        focus_camera_id=None,
        recent_events=events,
        now=now,
    )
    focus = resolve_focus_state(
        db,
        user_id=user_id,
        channels=channels,
        result_statuses=result_statuses,
        recent_events=events,
        now=now,
    )
    channels = _mark_focused_channels(channels, focus_camera_id=focus.camera_id)
    media = build_media_descriptors(
        db=db,
        user_id=user_id,
        channels=channels,
        focus_camera_id=focus.camera_id,
        now=now,
    )
    events = merge_realtime_events(
        events,
        build_media_runtime_events(
            db=db,
            channels=channels,
            media=media,
            now=now,
            existing_events=events,
        ),
    )
    return RealtimeDashboardSnapshotRead(
        channels=channels,
        focus=focus,
        events=events,
        media=media,
        server_time=now,
        ws_ticket=issue_ws_ticket(user_id=user_id),
    )


def _load_dashboard_context(
    db: Session,
) -> tuple[list[Camera], dict[int, CameraResultStatusRead], dict[int, StreamSession], list[RealtimeEventRead]]:
    cameras = list_cameras(db)
    camera_ids = [camera.id for camera in cameras]
    runtime_manager = get_ingestion_runtime_manager()
    result_snapshots = {
        camera_id: runtime_manager.get_result_snapshot(camera_id)
        for camera_id in camera_ids
    }
    result_statuses = {
        item.camera_id: item
        for item in list_camera_result_statuses(db, camera_ids, result_snapshots)
    }
    active_sessions_by_camera = {
        stream_session.camera_id: stream_session
        for stream_session in list_stream_sessions(db)
        if stream_session.stopped_at is None
    }
    events = list_recent_realtime_events(db, camera_ids=camera_ids)
    return cameras, result_statuses, active_sessions_by_camera, events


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
    active_sessions_by_camera: dict[int, StreamSession],
    focus_camera_id: int | None,
    recent_events: list[RealtimeEventRead],
    now: datetime,
) -> list[RealtimeChannelSummaryRead]:
    event_counts: dict[int, int] = {}
    for event in recent_events:
        if event.camera_id is None:
            continue
        event_counts[event.camera_id] = event_counts.get(event.camera_id, 0) + 1

    latest_frame_summaries = list_camera_latest_frame_summaries(
        db,
        [camera.id for camera in cameras],
    )
    focus_recommended_cameras = {
        event.camera_id
        for event in recent_events
        if event.camera_id is not None and event.focus_recommended
    }
    summaries: list[RealtimeChannelSummaryRead] = []
    for camera in cameras:
        active_session = active_sessions_by_camera.get(camera.id)
        result_status = result_statuses.get(camera.id)
        recording_status = get_camera_recording_status(db, camera.id)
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
        summaries.append(
            RealtimeChannelSummaryRead(
                camera_id=camera.id,
                camera_slug=camera.slug,
                display_name=camera.name,
                active_stream_session_id=None if active_session is None else active_session.id,
                stream_status="idle" if active_session is None else active_session.status,
                recording_health=str(recording_status["health_state"]),
                result_freshness=_result_freshness(result_status, now=now),
                alert_count=event_counts.get(camera.id, 0),
                latest_detection_count=int(latest_frame_summary["latest_detection_count"]),
                latest_track_count=int(latest_frame_summary["latest_track_count"]),
                focus_recommended=camera.id in focus_recommended_cameras,
                latest_error=latest_error,
                history_handoff_url=build_history_handoff(camera.id, anchor_at=anchor_at),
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
    now: datetime,
) -> list[RealtimeMediaDescriptorRead]:
    ttl_seconds = get_settings().realtime_media_ticket_ttl_seconds
    media_provider = RecordingSegmentHlsProvider()
    descriptors: list[RealtimeMediaDescriptorRead] = []
    for channel in channels:
        profile = "primary" if channel.camera_id == focus_camera_id else "tile"
        status = "unavailable"
        if channel.active_stream_session_id is not None:
            try:
                media_state = media_provider.materialize(
                    db,
                    camera_id=channel.camera_id,
                    camera_slug=channel.camera_slug,
                    stream_session_id=channel.active_stream_session_id,
                )
            except Exception:
                LOGGER.exception(
                    "Failed to refresh realtime media for camera %s stream session %s",
                    channel.camera_id,
                    channel.active_stream_session_id,
                )
                status = "degraded"
            else:
                status = media_state.profiles[profile].status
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
            )
        )
    return descriptors


def build_media_runtime_events(
    *,
    db: Session,
    channels: list[RealtimeChannelSummaryRead],
    media: list[RealtimeMediaDescriptorRead],
    now: datetime,
    existing_events: list[RealtimeEventRead],
) -> list[RealtimeEventRead]:
    channels_by_camera = {channel.camera_id: channel for channel in channels}
    existing_signatures = {
        (
            event.camera_id,
            event.event_type,
            event.title,
            event.detail,
        )
        for event in existing_events
        if event.source_kind == "platform"
        and event.event_type == "realtime_media_unavailable"
    }
    events: list[RealtimeEventRead] = []
    persisted_rows: list[PlatformRuntimeEvent] = []
    for descriptor in media:
        if descriptor.status == "ready":
            continue

        channel = channels_by_camera.get(descriptor.camera_id)
        if channel is None or channel.active_stream_session_id is None:
            continue

        severity = "critical" if descriptor.status == "degraded" else "warning"
        event = RealtimeEventRead(
            event_id=f"runtime-media-{descriptor.camera_id}-{descriptor.profile}",
            camera_id=descriptor.camera_id,
            event_type="realtime_media_unavailable",
            source_kind="platform",
            severity=severity,
            occurred_at=now,
            title=f"{channel.display_name} realtime media {descriptor.status}",
            detail=(
                f"{descriptor.profile} media is {descriptor.status} for "
                f"{channel.display_name} (stream status: {channel.stream_status})."
            ),
            focus_recommended=False,
            focus_reason=None,
        )
        signature = (
            event.camera_id,
            event.event_type,
            event.title,
            event.detail,
        )
        if signature in existing_signatures:
            continue

        events.append(event)
        persisted_rows.append(
            PlatformRuntimeEvent(
                camera_id=descriptor.camera_id,
                stream_session_id=channel.active_stream_session_id,
                event_type=event.event_type,
                source_kind="platform",
                severity=event.severity,
                title=event.title,
                detail=event.detail,
                focus_recommended=event.focus_recommended,
                focus_reason=event.focus_reason,
                occurred_at=now,
            )
        )

    if persisted_rows:
        db.add_all(persisted_rows)
        db.commit()

    return events


def merge_realtime_events(*event_groups: list[RealtimeEventRead]) -> list[RealtimeEventRead]:
    event_limit = get_settings().realtime_event_limit
    merged: list[RealtimeEventRead] = []
    for group in event_groups:
        if len(merged) >= event_limit:
            break
        ordered_group = sorted(
            group,
            key=lambda item: (item.occurred_at, item.event_id),
            reverse=True,
        )
        remaining = event_limit - len(merged)
        merged.extend(ordered_group[:remaining])
    return merged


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


def list_recent_realtime_events(
    db: Session,
    *,
    camera_ids: list[int],
) -> list[RealtimeEventRead]:
    event_limit = get_settings().realtime_event_limit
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
        .limit(event_limit)
    ).all()
    platform_events = [
        RealtimeEventRead(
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
        for row in platform_rows
    ]
    result_events = _list_recent_result_events(db, camera_ids=camera_ids, limit=event_limit)
    combined = sorted(
        platform_events + result_events,
        key=lambda item: (item.occurred_at, item.event_id),
        reverse=True,
    )
    return combined[:event_limit]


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

    cameras, result_statuses, active_sessions_by_camera, events = _load_dashboard_context(db)
    channels = build_channel_summaries(
        db,
        cameras=cameras,
        result_statuses=result_statuses,
        active_sessions_by_camera=active_sessions_by_camera,
        focus_camera_id=None,
        recent_events=events,
        now=datetime.now(UTC),
    )
    focus_state = resolve_focus_state(
        db,
        user_id=user_id,
        channels=channels,
        result_statuses=result_statuses,
        recent_events=events,
        now=datetime.now(UTC),
    )
    try:
        publish_focus_updated(user_id=user_id, focus=focus_state)
    except Exception:
        LOGGER.exception("Failed to publish realtime focus update for user %s", user_id)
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
    return query_camera_result_overlay(db, camera_id, start=start, end=end)


def build_history_handoff(camera_id: int, *, anchor_at: datetime | None) -> str:
    resolved_anchor_at = datetime.now(UTC) if anchor_at is None else _normalize_utc(anchor_at)
    return f"/history?camera_id={camera_id}&anchor_at={_isoformat_z(resolved_anchor_at)}"


def resolve_realtime_media_asset(
    db: Session,
    *,
    camera_id: int,
    profile: str,
    stream_session_id: int | None,
    asset_name: str,
) -> Path:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")
    try:
        return RecordingSegmentHlsProvider().resolve_asset_path(
            db,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session_id,
            profile=profile,
            asset_name=asset_name,
        )
    except OSError as error:
        raise RuntimeError(str(error)) from error
