"""Statistics aggregation service — computes and persists time-bucketed snapshots."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import Float, Integer, case, cast, func, select
from sqlalchemy.orm import Session

from apps.api.db.models import Camera
from apps.api.db.models.events import StatisticsSnapshot, TrackEvent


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
        ).where(
            TrackEvent.camera_id == camera_id,
            TrackEvent.occurred_at >= bucket_start,
            TrackEvent.occurred_at < bucket_end,
        )
    ).one()

    total = int(row.total or 0)
    entry_count = int(row.entry or 0)
    crossing_count = int(row.crossing or 0)
    dwell_count = int(row.dwell or 0)
    pedestrian_count = int(row.pedestrian or 0)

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
                TrackEvent.camera_id == camera_id,
                TrackEvent.event_type == "dwell",
                TrackEvent.occurred_at >= bucket_start,
                TrackEvent.occurred_at < bucket_end,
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
    snapshots = list(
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
    if snapshots or bucket_type != "hourly":
        return snapshots

    bucket_expr = func.date_trunc("hour", TrackEvent.occurred_at)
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
        .where(
            TrackEvent.camera_id == camera_id,
            TrackEvent.occurred_at >= start,
            TrackEvent.occurred_at < end,
        )
        .group_by(bucket_expr)
        .order_by(bucket_expr)
    ).all()

    return [
        _snapshot_from_event_row(
            row=row,
            camera_id=camera_id,
            bucket_start=row.bucket_start,
            bucket_end=row.bucket_start + timedelta(hours=1),
            row_id=-(index + 1),
        )
        for index, row in enumerate(rows)
    ]


def get_camera_summary(
    db: Session,
    *,
    camera_id: int,
    start: datetime,
    end: datetime,
) -> dict[str, object]:
    row = db.execute(
        select(
            func.coalesce(func.sum(StatisticsSnapshot.pedestrian_count), 0).label("pedestrian_count"),
            func.coalesce(func.sum(StatisticsSnapshot.region_entry_count), 0).label("region_entry_count"),
            func.coalesce(func.sum(StatisticsSnapshot.line_crossing_count), 0).label("line_crossing_count"),
            func.coalesce(func.sum(StatisticsSnapshot.dwell_event_count), 0).label("dwell_event_count"),
            func.coalesce(func.sum(StatisticsSnapshot.total_event_count), 0).label("total_event_count"),
            func.avg(StatisticsSnapshot.avg_dwell_seconds).label("avg_dwell_seconds"),
        ).where(
            StatisticsSnapshot.camera_id == camera_id,
            StatisticsSnapshot.bucket_start >= start,
            StatisticsSnapshot.bucket_start < end,
        )
    ).one()

    if int(row.total_event_count or 0) == 0:
        row = db.execute(
            select(
                func.count(TrackEvent.track_id.distinct()).label("pedestrian_count"),
                _event_count_expr("region_entry").label("region_entry_count"),
                _event_count_expr("line_crossing").label("line_crossing_count"),
                _event_count_expr("dwell").label("dwell_event_count"),
                func.count(TrackEvent.id).label("total_event_count"),
                _avg_dwell_expr().label("avg_dwell_seconds"),
            ).where(
                TrackEvent.camera_id == camera_id,
                TrackEvent.occurred_at >= start,
                TrackEvent.occurred_at < end,
            )
        ).one()

    avg_dwell = round(float(row.avg_dwell_seconds), 1) if row.avg_dwell_seconds is not None else None

    return {
        "camera_id": camera_id,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "pedestrian_count": int(row.pedestrian_count),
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
    from apps.api.db.models.results import TrackPoint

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


__all__ = [
    "compute_hourly_snapshot",
    "get_camera_summary",
    "get_heatmap_grid",
    "get_traffic_trend",
    "get_trajectories",
    "refresh_statistics_for_camera",
]
