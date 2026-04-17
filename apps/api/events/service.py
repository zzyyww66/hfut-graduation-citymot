"""Event generation service — shared between realtime and offline analysis paths."""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.db.models.events import RegionRule, TrackEvent
from apps.api.events.evaluator import (
    BEHAVIOR_RULE_SENTINEL,
    PendingEvent,
    RegionRuleSnapshot,
    RuleEvaluator,
    TrackPointData,
)

LOGGER = logging.getLogger(__name__)

_EVALUATOR_CACHE: dict[tuple[int, int, int], RuleEvaluator] = {}
_BEHAVIOR_RULE_CACHE: dict[int, int] = {}  # camera_id -> rule_id


def load_active_rules_for_camera(db: Session, camera_id: int) -> list[RegionRuleSnapshot]:
    rows = db.scalars(
        select(RegionRule).where(
            RegionRule.camera_id == camera_id,
            RegionRule.status == "active",
        )
    ).all()
    snapshots: list[RegionRuleSnapshot] = []
    for row in rows:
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
            RegionRule.name == "__behavior_auto__",
        )
    )
    if rule is None:
        rule = RegionRule(
            camera_id=camera_id,
            name="__behavior_auto__",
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
        evaluator = RuleEvaluator(rules)
        _EVALUATOR_CACHE[key] = evaluator
    return evaluator


def clear_evaluator_cache(
    *,
    camera_id: int,
    stream_session_id: int,
    version_id: int,
) -> None:
    _EVALUATOR_CACHE.pop((camera_id, stream_session_id, version_id), None)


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
) -> dict[str, int]:
    """Run event analysis on all existing track points for a camera.

    This processes historical data that was ingested before the event system
    existed. Groups track points by (version, session), orders by timestamp,
    and feeds them through the evaluator frame by frame.
    """
    from sqlalchemy import asc, func

    from apps.api.db.models.results import TrackPoint

    # Find all distinct (version, session) combinations for this camera
    groups = db.execute(
        select(
            TrackPoint.analysis_result_version_id,
            TrackPoint.stream_session_id,
        )
        .where(TrackPoint.camera_id == camera_id)
        .group_by(
            TrackPoint.analysis_result_version_id,
            TrackPoint.stream_session_id,
        )
    ).all()

    total_events = 0
    total_frames = 0

    for version_id, session_id in groups:
        evaluator = RuleEvaluator(load_active_rules_for_camera(db, camera_id))

        # Get all distinct timestamps for this group, ordered
        timestamps = db.execute(
            select(TrackPoint.absolute_timestamp)
            .where(
                TrackPoint.camera_id == camera_id,
                TrackPoint.analysis_result_version_id == version_id,
                TrackPoint.stream_session_id == session_id,
            )
            .distinct()
            .order_by(asc(TrackPoint.absolute_timestamp))
        ).scalars().all()

        for ts in timestamps:
            points = db.scalars(
                select(TrackPoint).where(
                    TrackPoint.camera_id == camera_id,
                    TrackPoint.analysis_result_version_id == version_id,
                    TrackPoint.stream_session_id == session_id,
                    TrackPoint.absolute_timestamp == ts,
                )
            ).all()

            tp_data = [
                TrackPointData.from_pixel(track_id=p.track_id, pixel_x=p.anchor_x, pixel_y=p.anchor_y)
                for p in points
            ]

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
    "generate_and_persist_events_for_frame",
    "get_or_create_behavior_rule",
    "get_or_create_evaluator",
    "load_active_rules_for_camera",
    "persist_track_events",
    "retroactive_analyze_camera",
]
