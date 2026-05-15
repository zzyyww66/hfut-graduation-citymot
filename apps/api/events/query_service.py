"""Event query service — filtering, pagination, CSV export."""

from __future__ import annotations

import csv
import io
from datetime import datetime

from sqlalchemy import and_, func, not_, select
from sqlalchemy.orm import Session

from apps.api.db.models.events import RegionRule, TrackEvent
from apps.api.events import OPERATIONAL_EVENT_TYPES
from apps.api.events.schemas import TrackEventListRead, TrackEventRead
from apps.api.events.service import is_auto_behavior_rule


def query_track_events(
    db: Session,
    *,
    camera_ids: list[int] | None = None,
    event_types: list[str] | None = None,
    rule_ids: list[int] | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> TrackEventListRead:
    filters = _build_filters(
        db=db,
        camera_ids=camera_ids,
        event_types=event_types,
        rule_ids=rule_ids,
        start=start,
        end=end,
    )

    total_count = db.execute(
        select(func.count(TrackEvent.id)).where(*filters)
    ).scalar_one()

    rows = db.execute(
        select(TrackEvent, RegionRule.name.label("rule_name"))
        .outerjoin(RegionRule, TrackEvent.rule_id == RegionRule.id)
        .where(*filters)
        .order_by(TrackEvent.occurred_at.desc(), TrackEvent.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    events = [
        TrackEventRead(
            id=row.TrackEvent.id,
            camera_id=row.TrackEvent.camera_id,
            analysis_result_version_id=row.TrackEvent.analysis_result_version_id,
            stream_session_id=row.TrackEvent.stream_session_id,
            rule_id=row.TrackEvent.rule_id,
            rule_name=row.rule_name,
            track_id=row.TrackEvent.track_id,
            event_type=row.TrackEvent.event_type,
            occurred_at=row.TrackEvent.occurred_at,
            detail=row.TrackEvent.detail,
            created_at=row.TrackEvent.created_at,
        )
        for row in rows
    ]

    return TrackEventListRead(events=events, total_count=int(total_count))


def export_track_events_csv(
    db: Session,
    *,
    camera_ids: list[int] | None = None,
    event_types: list[str] | None = None,
    rule_ids: list[int] | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> str:
    filters = _build_filters(
        db=db,
        camera_ids=camera_ids,
        event_types=event_types,
        rule_ids=rule_ids,
        start=start,
        end=end,
    )

    rows = db.execute(
        select(TrackEvent, RegionRule.name.label("rule_name"))
        .outerjoin(RegionRule, TrackEvent.rule_id == RegionRule.id)
        .where(*filters)
        .order_by(TrackEvent.occurred_at.desc(), TrackEvent.id.desc())
    ).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["timestamp", "camera_id", "rule_name", "event_type", "track_id", "detail"])
    for row in rows:
        te = row.TrackEvent
        writer.writerow([
            te.occurred_at.isoformat() if te.occurred_at else "",
            te.camera_id,
            row.rule_name or "",
            te.event_type,
            te.track_id,
            str(te.detail) if te.detail else "",
        ])
    return output.getvalue()


def _build_filters(
    *,
    db: Session,
    camera_ids: list[int] | None,
    event_types: list[str] | None,
    rule_ids: list[int] | None,
    start: datetime | None,
    end: datetime | None,
) -> list:
    filters: list = []
    if camera_ids:
        filters.append(TrackEvent.camera_id.in_(camera_ids))
    if event_types:
        filters.append(TrackEvent.event_type.in_(event_types))
    if rule_ids:
        filters.append(TrackEvent.rule_id.in_(rule_ids))
    if start is not None:
        filters.append(TrackEvent.occurred_at >= start)
    if end is not None:
        filters.append(TrackEvent.occurred_at <= end)
    auto_rule_ids = _auto_behavior_rule_ids(db, camera_ids=camera_ids)
    if auto_rule_ids:
        filters.append(
            not_(
                and_(
                    TrackEvent.rule_id.in_(auto_rule_ids),
                    TrackEvent.event_type.in_(OPERATIONAL_EVENT_TYPES),
                )
            )
        )
    return filters


def _auto_behavior_rule_ids(db: Session, *, camera_ids: list[int] | None) -> list[int]:
    statement = select(RegionRule)
    if camera_ids:
        statement = statement.where(RegionRule.camera_id.in_(camera_ids))
    rows = db.scalars(statement).all()
    return [int(row.id) for row in rows if is_auto_behavior_rule(row)]


__all__ = [
    "export_track_events_csv",
    "query_track_events",
]
