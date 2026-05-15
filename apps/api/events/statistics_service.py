"""Statistics aggregation service — computes and persists time-bucketed snapshots."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import Float, Integer, case, cast, func, select
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from apps.api.db.models import Camera
from apps.api.db.models.events import RegionRule, StatisticsSnapshot, TrackEvent
from apps.api.db.models.results import TrackPoint
from apps.api.events import OPERATIONAL_EVENT_TYPES


def _camera_dimensions(db: Session, camera_id: int) -> tuple[float, float]:
    row = db.execute(
        select(Camera.frame_width, Camera.frame_height).where(Camera.id == camera_id)
    ).one_or_none()
    width = float(row.frame_width) if row is not None and row.frame_width else 1280.0
    height = float(row.frame_height) if row is not None and row.frame_height else 720.0
    return max(width, 1.0), max(height, 1.0)


def _event_count_expr(event_type: str):
    return func.coalesce(func.sum(case((TrackEvent.event_type == event_type, 1), else_=0)), 0)


def _avg_dwell_expr():
    return func.avg(cast(TrackEvent.detail["dwell_seconds"].as_string(), Float))


def _auto_behavior_rule_ids(db: Session, *, camera_id: int) -> list[int]:
    rows = db.scalars(select(RegionRule).where(RegionRule.camera_id == camera_id)).all()
    rule_ids: list[int] = []
    for row in rows:
        config = row.config if isinstance(row.config, dict) else {}
        if row.name == "__behavior_auto__" or config.get("auto_generated") is True:
            rule_ids.append(int(row.id))
    return rule_ids


def _dialect_name(db: Session) -> str:
    bind = db.get_bind()
    return getattr(getattr(bind, "dialect", None), "name", "")


def _hour_bucket_expr(db: Session, column: ColumnElement):
    if _dialect_name(db) == "sqlite":
        return func.strftime("%Y-%m-%d %H:00:00", column)
    return func.date_trunc("hour", column)


def _coerce_bucket_start(value: object) -> datetime:
    if isinstance(value, datetime):
        return value
    text = str(value)
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def _event_filters(db: Session, *, camera_id: int, start: datetime, end: datetime) -> list:
    filters = [
        TrackEvent.camera_id == camera_id,
        TrackEvent.occurred_at >= start,
        TrackEvent.occurred_at < end,
        TrackEvent.event_type.in_(OPERATIONAL_EVENT_TYPES),
    ]
    auto_rule_ids = _auto_behavior_rule_ids(db, camera_id=camera_id)
    if auto_rule_ids:
        filters.append(TrackEvent.rule_id.not_in(auto_rule_ids))
    return filters


def _pedestrian_count_from_track_points(db: Session, *, camera_id: int, start: datetime, end: datetime) -> int:
    return int(
        db.scalar(
            select(func.count(TrackPoint.track_id.distinct())).where(
                TrackPoint.camera_id == camera_id,
                TrackPoint.absolute_timestamp >= start,
                TrackPoint.absolute_timestamp < end,
            )
        )
        or 0
    )


def _snapshot_from_event_row(*, row: object, camera_id: int, bucket_start: datetime, bucket_end: datetime, row_id: int):
    avg_dwell_raw = getattr(row, "avg_dwell_seconds", None)
    avg_dwell = round(float(avg_dwell_raw), 1) if avg_dwell_raw is not None else None
    return SimpleNamespace(
        id=row_id,
        camera_id=camera_id,
        bucket_type="hourly",
        bucket_start=bucket_start,
        bucket_end=bucket_end,
        pedestrian_count=int(getattr(row, "pedestrian_count", 0) or 0),
        region_entry_count=int(getattr(row, "region_entry_count", 0) or 0),
        line_crossing_count=int(getattr(row, "line_crossing_count", 0) or 0),
        dwell_event_count=int(getattr(row, "dwell_event_count", 0) or 0),
        total_event_count=int(getattr(row, "total_event_count", 0) or 0),
        avg_dwell_seconds=avg_dwell,
        computed_at=datetime.utcnow(),
    )


def _row_as_dict(row: Row) -> dict[str, object]:
    return dict(row._mapping)


def compute_hourly_snapshot(
    db: Session,
    *,
    camera_id: int,
    bucket_start: datetime,
) -> StatisticsSnapshot:
    bucket_end = bucket_start + timedelta(hours=1)

    row = db.execute(
        select(
            func.count(TrackEvent.id).label("total"),
            func.count(func.nullif(TrackEvent.event_type != "region_entry", True)).label("entry"),
            func.count(func.nullif(TrackEvent.event_type != "region_exit", True)).label("exit_count"),
            func.count(func.nullif(TrackEvent.event_type != "line_crossing", True)).label("crossing"),
            func.count(func.nullif(TrackEvent.event_type != "dwell", True)).label("dwell"),
            func.count(TrackEvent.track_id.distinct()).label("pedestrian"),
        ).where(*_event_filters(db, camera_id=camera_id, start=bucket_start, end=bucket_end))
    ).one()

    total = int(row.total or 0)
    entry_count = int(row.entry or 0)
    crossing_count = int(row.crossing or 0)
    dwell_count = int(row.dwell or 0)
    pedestrian_count = _pedestrian_count_from_track_points(
        db,
        camera_id=camera_id,
        start=bucket_start,
        end=bucket_end,
    )

    avg_dwell: float | None = None
    if dwell_count > 0:
        avg_result = db.execute(
            select(
                func.avg(
                    cast(
                        TrackEvent.detail["dwell_seconds"].as_string(),
                        Float,
                    )
                )
            ).where(
                *_event_filters(db, camera_id=camera_id, start=bucket_start, end=bucket_end),
                TrackEvent.event_type == "dwell",
            )
        ).scalar()
        if avg_result is not None:
            avg_dwell = round(float(avg_result), 1)

    existing = db.execute(
        select(StatisticsSnapshot).where(
            StatisticsSnapshot.camera_id == camera_id,
            StatisticsSnapshot.bucket_type == "hourly",
            StatisticsSnapshot.bucket_start == bucket_start,
        )
    ).scalar_one_or_none()

    now = datetime.utcnow()
    if existing is not None:
        existing.bucket_end = bucket_end
        existing.pedestrian_count = pedestrian_count
        existing.region_entry_count = entry_count
        existing.line_crossing_count = crossing_count
        existing.dwell_event_count = dwell_count
        existing.total_event_count = total
        existing.avg_dwell_seconds = avg_dwell
        existing.computed_at = now
        db.flush()
        return existing

    snapshot = StatisticsSnapshot(
        camera_id=camera_id,
        bucket_type="hourly",
        bucket_start=bucket_start,
        bucket_end=bucket_end,
        pedestrian_count=pedestrian_count,
        region_entry_count=entry_count,
        line_crossing_count=crossing_count,
        dwell_event_count=dwell_count,
        total_event_count=total,
        avg_dwell_seconds=avg_dwell,
    )
    db.add(snapshot)
    db.flush()
    return snapshot


def refresh_statistics_for_camera(
    db: Session,
    *,
    camera_id: int,
    since: datetime,
    until: datetime,
) -> int:
    bucket_start = since.replace(minute=0, second=0, microsecond=0)
    count = 0
    while bucket_start < until:
        compute_hourly_snapshot(db, camera_id=camera_id, bucket_start=bucket_start)
        bucket_start += timedelta(hours=1)
        count += 1
    return count


def get_traffic_trend(
    db: Session,
    *,
    camera_id: int,
    start: datetime,
    end: datetime,
    bucket_type: str = "hourly",
) -> list[StatisticsSnapshot]:
    if bucket_type != "hourly":
        return list(
            db.scalars(
                select(StatisticsSnapshot)
                .where(
                    StatisticsSnapshot.camera_id == camera_id,
                    StatisticsSnapshot.bucket_type == bucket_type,
                    StatisticsSnapshot.bucket_start >= start,
                    StatisticsSnapshot.bucket_start < end,
                )
                .order_by(StatisticsSnapshot.bucket_start)
            ).all()
        )

    bucket_expr = _hour_bucket_expr(db, TrackEvent.occurred_at)
    rows = db.execute(
        select(
            bucket_expr.label("bucket_start"),
            func.count(TrackEvent.id).label("total_event_count"),
            _event_count_expr("region_entry").label("region_entry_count"),
            _event_count_expr("line_crossing").label("line_crossing_count"),
            _event_count_expr("dwell").label("dwell_event_count"),
            func.count(TrackEvent.track_id.distinct()).label("pedestrian_count"),
            _avg_dwell_expr().label("avg_dwell_seconds"),
        )
        .where(*_event_filters(db, camera_id=camera_id, start=start, end=end))
        .group_by(bucket_expr)
        .order_by(bucket_expr)
    ).all()
    pedestrian_bucket_expr = _hour_bucket_expr(db, TrackPoint.absolute_timestamp)
    pedestrian_counts = {
        _coerce_bucket_start(bucket_start): int(count or 0)
        for bucket_start, count in db.execute(
            select(
                pedestrian_bucket_expr.label("bucket_start"),
                func.count(TrackPoint.track_id.distinct()).label("pedestrian_count"),
            )
            .where(
                TrackPoint.camera_id == camera_id,
                TrackPoint.absolute_timestamp >= start,
                TrackPoint.absolute_timestamp < end,
            )
            .group_by(pedestrian_bucket_expr)
        ).all()
    }

    snapshots: list[StatisticsSnapshot] = []
    for index, row in enumerate(rows):
        row_data = _row_as_dict(row)
        row_data["pedestrian_count"] = pedestrian_counts.get(_coerce_bucket_start(row.bucket_start), 0)
        snapshots.append(
            _snapshot_from_event_row(
                row=SimpleNamespace(**row_data),
                camera_id=camera_id,
                bucket_start=_coerce_bucket_start(row.bucket_start),
                bucket_end=_coerce_bucket_start(row.bucket_start) + timedelta(hours=1),
                row_id=-(index + 1),
            )
        )
    return snapshots


def get_camera_summary(
    db: Session,
    *,
    camera_id: int,
    start: datetime,
    end: datetime,
) -> dict[str, object]:
    row = db.execute(
        select(
            _event_count_expr("region_entry").label("region_entry_count"),
            _event_count_expr("line_crossing").label("line_crossing_count"),
            _event_count_expr("dwell").label("dwell_event_count"),
            func.count(TrackEvent.id).label("total_event_count"),
            _avg_dwell_expr().label("avg_dwell_seconds"),
        ).where(*_event_filters(db, camera_id=camera_id, start=start, end=end))
    ).one()
    pedestrian_count = _pedestrian_count_from_track_points(
        db,
        camera_id=camera_id,
        start=start,
        end=end,
    )

    avg_dwell = round(float(row.avg_dwell_seconds), 1) if row.avg_dwell_seconds is not None else None

    return {
        "camera_id": camera_id,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "pedestrian_count": pedestrian_count,
        "region_entry_count": int(row.region_entry_count),
        "line_crossing_count": int(row.line_crossing_count),
        "dwell_event_count": int(row.dwell_event_count),
        "total_event_count": int(row.total_event_count),
        "avg_dwell_seconds": avg_dwell,
    }


def get_heatmap_grid(
    db: Session,
    *,
    camera_id: int,
    start: datetime,
    end: datetime,
    grid_size: int = 30,
) -> list[list[int]]:
    """Return a grid_size x grid_size heatmap of track point density."""
    frame_width, frame_height = _camera_dimensions(db, camera_id)
    gs = float(grid_size)
    col_expr = func.least(cast(TrackPoint.anchor_x / frame_width * gs, Integer), grid_size - 1)
    row_expr = func.least(cast(TrackPoint.anchor_y / frame_height * gs, Integer), grid_size - 1)

    rows = db.execute(
        select(row_expr.label("r"), col_expr.label("c"), func.count().label("cnt"))
        .where(
            TrackPoint.camera_id == camera_id,
            TrackPoint.absolute_timestamp >= start,
            TrackPoint.absolute_timestamp < end,
            TrackPoint.anchor_x >= 0,
            TrackPoint.anchor_y >= 0,
        )
        .group_by("r", "c")
    ).all()

    grid = [[0] * grid_size for _ in range(grid_size)]
    for r, c, cnt in rows:
        ri, ci = int(r), int(c)
        if 0 <= ri < grid_size and 0 <= ci < grid_size:
            grid[ri][ci] = int(cnt)
    return grid


def get_trajectories(
    db: Session,
    *,
    camera_id: int,
    start: datetime,
    end: datetime,
    limit: int = 50,
    max_points_per_track: int = 30,
) -> list[list[dict[str, float]]]:
    """Return sampled trajectories as lists of {x, y} points (normalized 0-1).

    Uses raw SQL with window functions to sample points in-database,
    avoiding loading hundreds of thousands of ORM objects into Python.
    """
    from sqlalchemy import text

    # Single SQL query: find top tracks, rank their points, sample evenly
    raw = text("""
        WITH top_tracks AS (
            SELECT track_id, count(*) AS cnt
            FROM track_points
            WHERE camera_id = :cam AND absolute_timestamp >= :t0 AND absolute_timestamp < :t1
            GROUP BY track_id
            ORDER BY cnt DESC
            LIMIT :lim
        ),
        numbered AS (
            SELECT tp.track_id, tp.anchor_x, tp.anchor_y,
                   ROW_NUMBER() OVER (PARTITION BY tp.track_id ORDER BY tp.absolute_timestamp) AS rn,
                   t.cnt
            FROM track_points tp
            JOIN top_tracks t USING (track_id)
            WHERE tp.camera_id = :cam AND tp.absolute_timestamp >= :t0 AND tp.absolute_timestamp < :t1
        )
        SELECT track_id, anchor_x, anchor_y
        FROM numbered
        WHERE cnt <= :maxp OR rn % GREATEST(cnt / :maxp, 1) = 1
        ORDER BY track_id, rn
    """)

    rows = db.execute(raw, {
        "cam": camera_id, "t0": start, "t1": end,
        "lim": limit, "maxp": max_points_per_track,
    }).all()
    frame_width, frame_height = _camera_dimensions(db, camera_id)

    # Group by track_id
    trajectories: list[list[dict[str, float]]] = []
    current_track_id: int | None = None
    current_points: list[dict[str, float]] = []
    for tid, ax, ay in rows:
        tid_int = int(tid)
        if tid_int != current_track_id:
            if current_points:
                trajectories.append(current_points)
            current_track_id = tid_int
            current_points = []
        current_points.append({"x": round(float(ax) / frame_width, 4), "y": round(float(ay) / frame_height, 4)})
    if current_points:
        trajectories.append(current_points)

    return trajectories


def get_rule_event_counts(
    db: Session,
    *,
    camera_ids: list[int] | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[dict[str, object]]:
    filters = [TrackEvent.event_type.in_(OPERATIONAL_EVENT_TYPES)]
    if camera_ids:
        filters.append(TrackEvent.camera_id.in_(camera_ids))
    if start is not None:
        filters.append(TrackEvent.occurred_at >= start)
    if end is not None:
        filters.append(TrackEvent.occurred_at < end)

    rows = db.execute(
        select(
            RegionRule.id.label("rule_id"),
            RegionRule.name.label("rule_name"),
            RegionRule.rule_type.label("rule_type"),
            RegionRule.camera_id.label("camera_id"),
            func.count(TrackEvent.id).label("event_count"),
            _event_count_expr("region_entry").label("region_entry_count"),
            _event_count_expr("region_exit").label("region_exit_count"),
            _event_count_expr("line_crossing").label("line_crossing_count"),
            _event_count_expr("dwell").label("dwell_event_count"),
            func.count(TrackEvent.track_id.distinct()).label("unique_track_count"),
        )
        .join(TrackEvent, TrackEvent.rule_id == RegionRule.id)
        .where(*filters)
        .group_by(RegionRule.id, RegionRule.name, RegionRule.rule_type, RegionRule.camera_id)
        .order_by(func.count(TrackEvent.id).desc(), RegionRule.id.asc())
    ).all()

    return [
        {
            "rule_id": int(row.rule_id),
            "rule_name": str(row.rule_name),
            "rule_type": str(row.rule_type),
            "camera_id": int(row.camera_id),
            "event_count": int(row.event_count or 0),
            "region_entry_count": int(row.region_entry_count or 0),
            "region_exit_count": int(row.region_exit_count or 0),
            "line_crossing_count": int(row.line_crossing_count or 0),
            "dwell_event_count": int(row.dwell_event_count or 0),
            "unique_track_count": int(row.unique_track_count or 0),
        }
        for row in rows
    ]


__all__ = [
    "compute_hourly_snapshot",
    "get_camera_summary",
    "get_heatmap_grid",
    "get_rule_event_counts",
    "get_traffic_trend",
    "get_trajectories",
    "refresh_statistics_for_camera",
]
