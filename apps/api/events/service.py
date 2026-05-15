"""Event generation service — shared between realtime and offline analysis paths."""

from __future__ import annotations

import logging
from itertools import groupby
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.db.models.events import RegionRule, StatisticsSnapshot, TrackEvent
from apps.api.events.evaluator import (
    BEHAVIOR_RULE_SENTINEL,
    PendingEvent,
    RegionRuleSnapshot,
    RuleEvaluator,
    TrackPointData,
)
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)

_EVALUATOR_CACHE: dict[tuple[int, int, int], RuleEvaluator] = {}
_BEHAVIOR_RULE_CACHE: dict[int, int] = {}  # camera_id -> rule_id
AUTO_BEHAVIOR_RULE_NAME = "__behavior_auto__"


def is_auto_behavior_rule(row: RegionRule) -> bool:
    config = row.config if isinstance(row.config, dict) else {}
    return bool(config.get("auto_generated")) or row.name == AUTO_BEHAVIOR_RULE_NAME


def load_active_rules_for_camera(db: Session, camera_id: int) -> list[RegionRuleSnapshot]:
    rows = db.scalars(
        select(RegionRule).where(
            RegionRule.camera_id == camera_id,
            RegionRule.status == "active",
        )
    ).all()
    snapshots: list[RegionRuleSnapshot] = []
    for row in rows:
        if is_auto_behavior_rule(row):
            continue
        points = row.geometry.get("points", []) if row.geometry else []
        polygon = [(float(p[0]), float(p[1])) for p in points if len(p) >= 2]
        snapshots.append(RegionRuleSnapshot(
            rule_id=row.id,
            rule_type=row.rule_type,
            polygon=polygon,
            config=row.config or {},
        ))
    return snapshots


def get_or_create_behavior_rule(db: Session, camera_id: int) -> int:
    """Get or lazily create the auto-generated behavior rule for a camera."""
    if camera_id in _BEHAVIOR_RULE_CACHE:
        return _BEHAVIOR_RULE_CACHE[camera_id]

    rule = db.scalar(
        select(RegionRule).where(
            RegionRule.camera_id == camera_id,
            RegionRule.name == AUTO_BEHAVIOR_RULE_NAME,
        )
    )
    if rule is None:
        rule = RegionRule(
            camera_id=camera_id,
            name=AUTO_BEHAVIOR_RULE_NAME,
            rule_type="region",
            geometry={"points": [[0, 0], [1, 0], [1, 1], [0, 1]]},
            status="active",
            config={"auto_generated": True},
        )
        db.add(rule)
        db.flush()

    _BEHAVIOR_RULE_CACHE[camera_id] = rule.id
    return rule.id


def get_or_create_evaluator(
    camera_id: int,
    stream_session_id: int,
    version_id: int,
    db: Session,
) -> RuleEvaluator:
    key = (camera_id, stream_session_id, version_id)
    evaluator = _EVALUATOR_CACHE.get(key)
    if evaluator is None:
        rules = load_active_rules_for_camera(db, camera_id)
        evaluator = RuleEvaluator(
            rules,
            enable_behavior_events=get_settings().event_behavior_detection_enabled,
        )
        _EVALUATOR_CACHE[key] = evaluator
    return evaluator


def clear_evaluator_cache(
    *,
    camera_id: int,
    stream_session_id: int,
    version_id: int,
) -> None:
    _EVALUATOR_CACHE.pop((camera_id, stream_session_id, version_id), None)


def clear_evaluator_cache_for_camera(camera_id: int) -> None:
    """Drop cached evaluators for a camera after its rules change."""
    for key in list(_EVALUATOR_CACHE):
        if key[0] == camera_id:
            _EVALUATOR_CACHE.pop(key, None)


def persist_track_events(
    db: Session,
    *,
    pending_events: list[PendingEvent],
    camera_id: int,
    analysis_result_version_id: int,
    stream_session_id: int,
) -> list[TrackEvent]:
    behavior_rule_id: int | None = None
    persisted: list[TrackEvent] = []
    for pe in pending_events:
        rule_id = pe.rule_id
        if rule_id == BEHAVIOR_RULE_SENTINEL:
            if behavior_rule_id is None:
                behavior_rule_id = get_or_create_behavior_rule(db, camera_id)
            rule_id = behavior_rule_id

        row = TrackEvent(
            camera_id=camera_id,
            analysis_result_version_id=analysis_result_version_id,
            stream_session_id=stream_session_id,
            rule_id=rule_id,
            track_id=pe.track_id,
            event_type=pe.event_type,
            occurred_at=pe.occurred_at,
            detail=pe.detail,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            persisted.append(row)
        except IntegrityError:
            pass
    return persisted


def generate_and_persist_events_for_frame(
    db: Session,
    *,
    evaluator: RuleEvaluator,
    camera_id: int,
    analysis_result_version_id: int,
    stream_session_id: int,
    track_points: list[TrackPointData],
    frame_timestamp: datetime,
) -> list[TrackEvent]:
    pending = evaluator.evaluate_frame(track_points, frame_timestamp)
    if not pending:
        return []
    return persist_track_events(
        db,
        pending_events=pending,
        camera_id=camera_id,
        analysis_result_version_id=analysis_result_version_id,
        stream_session_id=stream_session_id,
    )


def retroactive_analyze_camera(
    db: Session,
    *,
    camera_id: int,
    rule_id: int | None = None,
    reset_rule_events: bool = False,
    finalized_recordings_only: bool = False,
) -> dict[str, int]:
    """Run event analysis on all existing track points for a camera.

    This processes historical data that was ingested before the event system
    existed. Groups track points by (version, session), orders by timestamp,
    and feeds them through the evaluator frame by frame.
    """
    from sqlalchemy import asc

    from apps.api.db.models import Camera
    from apps.api.db.models.recordings import RecordingSegment
    from apps.api.db.models.results import TrackPoint

    if reset_rule_events and rule_id is not None:
        db.execute(
            delete(TrackEvent).where(
                TrackEvent.camera_id == camera_id,
                TrackEvent.rule_id == rule_id,
            )
        )
        db.execute(delete(StatisticsSnapshot).where(StatisticsSnapshot.camera_id == camera_id))
        db.flush()

    rules = load_active_rules_for_camera(db, camera_id)
    if rule_id is not None:
        rules = [rule for rule in rules if int(rule.rule_id) == int(rule_id)]
    if not rules:
        return {"camera_id": camera_id, "frames_processed": 0, "events_generated": 0}

    # Find all distinct (version, session) combinations for this camera
    group_statement = (
        select(
            TrackPoint.analysis_result_version_id,
            TrackPoint.stream_session_id,
        )
        .where(TrackPoint.camera_id == camera_id)
        .group_by(
            TrackPoint.analysis_result_version_id,
            TrackPoint.stream_session_id,
        )
    )
    if finalized_recordings_only:
        group_statement = (
            group_statement
            .join(
                RecordingSegment,
                (RecordingSegment.camera_id == TrackPoint.camera_id)
                & (RecordingSegment.stream_session_id == TrackPoint.stream_session_id)
                & (RecordingSegment.start_timestamp <= TrackPoint.absolute_timestamp)
                & (RecordingSegment.end_timestamp >= TrackPoint.absolute_timestamp),
            )
            .where(
                RecordingSegment.status == "finalized",
                RecordingSegment.integrity_flag == "ok",
            )
        )
    groups = db.execute(group_statement).all()

    total_events = 0
    total_frames = 0
    camera = db.get(Camera, camera_id)
    frame_width = float(camera.frame_width or 1280.0) if camera is not None else 1280.0
    frame_height = float(camera.frame_height or 720.0) if camera is not None else 720.0

    for version_id, session_id in groups:
        evaluator = RuleEvaluator(
            rules,
            enable_behavior_events=get_settings().event_behavior_detection_enabled,
        )

        points_statement = (
            select(
                TrackPoint.absolute_timestamp,
                TrackPoint.track_id,
                TrackPoint.anchor_x,
                TrackPoint.anchor_y,
            )
            .where(
                TrackPoint.camera_id == camera_id,
                TrackPoint.analysis_result_version_id == version_id,
                TrackPoint.stream_session_id == session_id,
            )
            .order_by(asc(TrackPoint.absolute_timestamp), asc(TrackPoint.track_id), asc(TrackPoint.id))
        )
        if finalized_recordings_only:
            points_statement = (
                points_statement
                .join(
                    RecordingSegment,
                    (RecordingSegment.camera_id == TrackPoint.camera_id)
                    & (RecordingSegment.stream_session_id == TrackPoint.stream_session_id)
                    & (RecordingSegment.start_timestamp <= TrackPoint.absolute_timestamp)
                    & (RecordingSegment.end_timestamp >= TrackPoint.absolute_timestamp),
                )
                .where(
                    RecordingSegment.status == "finalized",
                    RecordingSegment.integrity_flag == "ok",
                )
            )

        point_rows = db.execute(points_statement).all()
        for ts, rows_iter in groupby(point_rows, key=lambda row: row.absolute_timestamp):
            tp_data = []
            for row in rows_iter:
                tp_data.append(
                    TrackPointData.from_pixel(
                        track_id=row.track_id,
                        pixel_x=row.anchor_x,
                        pixel_y=row.anchor_y,
                        frame_width=frame_width,
                        frame_height=frame_height,
                    )
                )

            created = generate_and_persist_events_for_frame(
                db,
                evaluator=evaluator,
                camera_id=camera_id,
                analysis_result_version_id=version_id,
                stream_session_id=session_id,
                track_points=tp_data,
                frame_timestamp=ts,
            )
            total_events += len(created)
            total_frames += 1

        # Commit per group to avoid huge transactions
        db.commit()

    return {"camera_id": camera_id, "frames_processed": total_frames, "events_generated": total_events}


__all__ = [
    "clear_evaluator_cache",
    "clear_evaluator_cache_for_camera",
    "is_auto_behavior_rule",
    "generate_and_persist_events_for_frame",
    "get_or_create_behavior_rule",
    "get_or_create_evaluator",
    "load_active_rules_for_camera",
    "persist_track_events",
    "retroactive_analyze_camera",
]
