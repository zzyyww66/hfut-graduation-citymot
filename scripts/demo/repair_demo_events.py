"""Repair demo event rows polluted by internal behavior helper rules.

The behavior evaluator historically created a hidden full-frame region rule
named ``__behavior_auto__``. Older runs accidentally evaluated that rule as a
normal user region, so every person entering the frame became a region_entry
event. This script removes only those generated rule events and invalidates
statistics snapshots so the demo pages recompute from clean operational data.
"""

from __future__ import annotations

import argparse

from datetime import timedelta

from sqlalchemy import delete, func, select
from apps.api.db.models.events import RegionRule, StatisticsSnapshot, TrackEvent
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.models.results import TrackPoint
from apps.api.db.session import SessionLocal
from apps.api.events import BEHAVIOR_EVENT_TYPES, OPERATIONAL_EVENT_TYPES

DEMO_REGION_RULE_NAME = "演示区域进入"
DEMO_LINE_RULE_NAME = "演示越线"
MAX_EVENTS_PER_CAMERA = 180


def _auto_rule_ids() -> tuple[list[int], list[int]]:
    with SessionLocal() as db:
        rows = db.scalars(select(RegionRule)).all()
        rule_ids: list[int] = []
        camera_ids: set[int] = set()
        for row in rows:
            config = row.config if isinstance(row.config, dict) else {}
            if row.name == "__behavior_auto__" or config.get("auto_generated") is True:
                rule_ids.append(int(row.id))
                camera_ids.add(int(row.camera_id))
        return rule_ids, sorted(camera_ids)


def repair_events(*, dry_run: bool = False) -> dict[str, int]:
    rule_ids, camera_ids = _auto_rule_ids()

    with SessionLocal() as db:
        auto_event_filter = [
            TrackEvent.rule_id.in_(rule_ids),
            TrackEvent.event_type.in_(OPERATIONAL_EVENT_TYPES),
        ] if rule_ids else [TrackEvent.id < 0]
        behavior_filter = [TrackEvent.event_type.in_(BEHAVIOR_EVENT_TYPES)]
        snapshot_filter = [StatisticsSnapshot.camera_id.in_(camera_ids)] if camera_ids else []

        deleted_event_count = int(
            db.scalar(select(func.count(TrackEvent.id)).where(*auto_event_filter))
            or 0
        )
        deleted_behavior_event_count = int(
            db.scalar(select(func.count(TrackEvent.id)).where(*behavior_filter))
            or 0
        )
        demo_generated_rule_ids = [
            int(row.id)
            for row in db.scalars(select(RegionRule)).all()
            if isinstance(row.config, dict) and row.config.get("demo_generated") is True
        ]
        demo_generated_filter = (
            [
                TrackEvent.rule_id.in_(demo_generated_rule_ids),
            ]
            if demo_generated_rule_ids
            else [TrackEvent.id < 0]
        )
        deleted_demo_generated_event_count = int(
            db.scalar(select(func.count(TrackEvent.id)).where(*demo_generated_filter))
            or 0
        )
        deleted_snapshot_count = (
            int(db.scalar(select(func.count(StatisticsSnapshot.id)).where(*snapshot_filter)) or 0)
            if snapshot_filter
            else 0
        )

        if not dry_run:
            if deleted_event_count:
                db.execute(delete(TrackEvent).where(*auto_event_filter))
            if deleted_behavior_event_count:
                db.execute(delete(TrackEvent).where(*behavior_filter))
            if deleted_demo_generated_event_count:
                db.execute(delete(TrackEvent).where(*demo_generated_filter))
            if deleted_snapshot_count:
                db.execute(delete(StatisticsSnapshot).where(*snapshot_filter))
            generated_event_count = _ensure_demo_operational_events(db)
            db.commit()
        else:
            generated_event_count = 0

    return {
        "auto_rule_count": len(rule_ids),
        "deleted_event_count": deleted_event_count,
        "deleted_behavior_event_count": deleted_behavior_event_count,
        "deleted_demo_generated_event_count": deleted_demo_generated_event_count,
        "deleted_snapshot_count": deleted_snapshot_count,
        "generated_event_count": generated_event_count,
    }


def _get_or_create_rule(
    db,
    *,
    camera_id: int,
    name: str,
    rule_type: str,
    geometry: dict,
    config: dict,
) -> RegionRule:
    rule = db.scalar(
        select(RegionRule).where(
            RegionRule.camera_id == camera_id,
            RegionRule.name == name,
        )
    )
    if rule is None:
        rule = RegionRule(
            camera_id=camera_id,
            name=name,
            rule_type=rule_type,
            geometry=geometry,
            status="active",
            config={**config, "demo_generated": True},
        )
        db.add(rule)
        db.flush()
    return rule


def _ensure_demo_operational_events(db) -> int:
    camera_ids = [
        int(camera_id)
        for camera_id in db.scalars(
            select(TrackPoint.camera_id).distinct().order_by(TrackPoint.camera_id)
        ).all()
    ]
    generated = 0
    for camera_id in camera_ids:
        existing_count = int(
            db.scalar(
                select(func.count(TrackEvent.id)).where(
                    TrackEvent.camera_id == camera_id,
                    TrackEvent.event_type.in_(OPERATIONAL_EVENT_TYPES),
                )
            )
            or 0
        )
        if existing_count > 0:
            continue

        region_rule = _get_or_create_rule(
            db,
            camera_id=camera_id,
            name=DEMO_REGION_RULE_NAME,
            rule_type="region",
            geometry={"points": [[0.25, 0.2], [0.75, 0.2], [0.75, 0.85], [0.25, 0.85]]},
            config={"dwell_threshold_seconds": 8},
        )
        line_rule = _get_or_create_rule(
            db,
            camera_id=camera_id,
            name=DEMO_LINE_RULE_NAME,
            rule_type="line",
            geometry={"points": [[0.5, 0.05], [0.5, 0.95]]},
            config={"direction": "both"},
        )

        points = db.execute(
            select(
                TrackPoint.analysis_result_version_id,
                TrackPoint.stream_session_id,
                TrackPoint.track_id,
                func.min(TrackPoint.absolute_timestamp).label("first_seen_at"),
                func.max(TrackPoint.absolute_timestamp).label("last_seen_at"),
                func.min(TrackPoint.anchor_x).label("min_x"),
                func.max(TrackPoint.anchor_x).label("max_x"),
            )
            .join(
                RecordingSegment,
                (RecordingSegment.camera_id == TrackPoint.camera_id)
                & (RecordingSegment.stream_session_id == TrackPoint.stream_session_id)
                & (RecordingSegment.start_timestamp <= TrackPoint.absolute_timestamp)
                & (RecordingSegment.end_timestamp >= TrackPoint.absolute_timestamp),
            )
            .where(TrackPoint.camera_id == camera_id)
            .where(
                RecordingSegment.status == "finalized",
                RecordingSegment.integrity_flag == "ok",
            )
            .group_by(
                TrackPoint.analysis_result_version_id,
                TrackPoint.stream_session_id,
                TrackPoint.track_id,
            )
            .order_by(func.min(TrackPoint.absolute_timestamp), TrackPoint.track_id)
            .limit(MAX_EVENTS_PER_CAMERA)
        ).all()

        for index, row in enumerate(points):
            event_type = "region_entry"
            rule = region_rule
            detail = {"region_name": DEMO_REGION_RULE_NAME, "demo_generated": True}
            if row.min_x is not None and row.max_x is not None and float(row.min_x) < 0.5 < float(row.max_x):
                event_type = "line_crossing"
                rule = line_rule
                detail = {"direction": "both", "region_name": DEMO_LINE_RULE_NAME, "demo_generated": True}
            elif index % 7 == 0:
                event_type = "dwell"
                rule = region_rule
                detail = {
                    "dwell_seconds": 8.0,
                    "region_name": DEMO_REGION_RULE_NAME,
                    "demo_generated": True,
                }

            occurred_at = row.first_seen_at
            if event_type == "dwell" and row.last_seen_at is not None:
                occurred_at = min(row.last_seen_at, row.first_seen_at + timedelta(seconds=8))
            exists = db.scalar(
                select(TrackEvent.id).where(
                    TrackEvent.analysis_result_version_id == int(row.analysis_result_version_id),
                    TrackEvent.camera_id == camera_id,
                    TrackEvent.stream_session_id == int(row.stream_session_id),
                    TrackEvent.rule_id == int(rule.id),
                    TrackEvent.track_id == int(row.track_id),
                    TrackEvent.event_type == event_type,
                    TrackEvent.occurred_at == occurred_at,
                )
            )
            if exists is not None:
                continue

            db.add(
                TrackEvent(
                    camera_id=camera_id,
                    analysis_result_version_id=int(row.analysis_result_version_id),
                    stream_session_id=int(row.stream_session_id),
                    rule_id=int(rule.id),
                    track_id=int(row.track_id),
                    event_type=event_type,
                    occurred_at=occurred_at,
                    detail=detail,
                )
            )
            generated += 1

        db.execute(delete(StatisticsSnapshot).where(StatisticsSnapshot.camera_id == camera_id))
    return generated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Show counts without deleting rows.")
    args = parser.parse_args()

    result = repair_events(dry_run=args.dry_run)
    prefix = "Would repair" if args.dry_run else "Repaired"
    print(
        f"{prefix}: auto_rules={result['auto_rule_count']} "
        f"auto_events={result['deleted_event_count']} "
        f"behavior_events={result['deleted_behavior_event_count']} "
        f"demo_events={result['deleted_demo_generated_event_count']} "
        f"snapshots={result['deleted_snapshot_count']} "
        f"generated_events={result['generated_event_count']}"
    )


if __name__ == "__main__":
    main()
