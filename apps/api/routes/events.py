import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_permission
from apps.api.db.models.events import RegionRule
from apps.api.devices.service import list_cameras
from apps.api.events.query_service import export_track_events_csv, query_track_events
from apps.api.events.rules_service import (
    RuleNotFoundError,
    RuleValidationError,
    create_region_rule,
    delete_region_rule,
    list_region_rules,
    update_region_rule,
)
from apps.api.events.schemas import (
    CameraStatisticsSummaryRead,
    EventCameraRead,
    RegionRuleCreate,
    RegionRuleRead,
    RegionRuleUpdate,
    RuleEventCountListRead,
    RuleEventCountRead,
    StatisticsSnapshotRead,
    TrackEventListRead,
    TrafficTrendRead,
)
from apps.api.events.service import clear_evaluator_cache_for_camera, retroactive_analyze_camera
from apps.api.events.statistics_service import (
    get_camera_summary,
    get_rule_event_counts,
    get_traffic_trend,
    refresh_statistics_for_camera,
)

router = APIRouter(prefix="/events", tags=["events"])
LOGGER = logging.getLogger(__name__)


def _not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


# --- Region Rules ---


@router.get("/cameras", response_model=list[EventCameraRead])
def get_event_cameras(
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:view")),
) -> list[EventCameraRead]:
    return [EventCameraRead.model_validate(camera) for camera in list_cameras(db)]


@router.get("/rules", response_model=list[RegionRuleRead])
def get_rules(
    camera_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:view")),
) -> list[RegionRuleRead]:
    rules = list_region_rules(db, camera_id=camera_id)
    return [RegionRuleRead.model_validate(r) for r in rules]


@router.post("/rules", response_model=RegionRuleRead, status_code=status.HTTP_201_CREATED)
def post_rule(
    payload: RegionRuleCreate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:manage")),
) -> RegionRuleRead:
    try:
        rule = create_region_rule(db, payload)
    except RuleValidationError as e:
        raise _bad_request(str(e)) from e
    retroactive_analyze_camera(
        db,
        camera_id=rule.camera_id,
        rule_id=rule.id,
        reset_rule_events=True,
        finalized_recordings_only=True,
    )
    db.commit()
    clear_evaluator_cache_for_camera(rule.camera_id)
    db.refresh(rule)
    return RegionRuleRead.model_validate(rule)


@router.patch("/rules/{rule_id}", response_model=RegionRuleRead)
def patch_rule(
    rule_id: int,
    payload: RegionRuleUpdate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:manage")),
) -> RegionRuleRead:
    try:
        rule = update_region_rule(db, rule_id, payload)
    except RuleNotFoundError as e:
        raise _not_found(str(e)) from e
    except RuleValidationError as e:
        raise _bad_request(str(e)) from e
    retroactive_analyze_camera(
        db,
        camera_id=rule.camera_id,
        rule_id=rule.id,
        reset_rule_events=True,
        finalized_recordings_only=True,
    )
    db.commit()
    clear_evaluator_cache_for_camera(rule.camera_id)
    db.refresh(rule)
    return RegionRuleRead.model_validate(rule)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:manage")),
) -> None:
    try:
        rule = db.get(RegionRule, rule_id)
        camera_id = rule.camera_id if rule is not None else None
        delete_region_rule(db, rule_id)
    except RuleNotFoundError as e:
        raise _not_found(str(e)) from e
    db.commit()
    if camera_id is not None:
        clear_evaluator_cache_for_camera(camera_id)


# --- Track Events ---


@router.get("/track-events", response_model=TrackEventListRead)
def get_track_events(
    camera_ids: list[int] | None = Query(default=None),
    event_types: list[str] | None = Query(default=None),
    rule_ids: list[int] | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:view")),
) -> TrackEventListRead:
    return query_track_events(
        db,
        camera_ids=camera_ids,
        event_types=event_types,
        rule_ids=rule_ids,
        start=start,
        end=end,
        limit=limit,
        offset=offset,
    )


@router.get("/track-events/export")
def export_track_events(
    camera_ids: list[int] | None = Query(default=None),
    event_types: list[str] | None = Query(default=None),
    rule_ids: list[int] | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:view")),
) -> PlainTextResponse:
    csv_content = export_track_events_csv(
        db,
        camera_ids=camera_ids,
        event_types=event_types,
        rule_ids=rule_ids,
        start=start,
        end=end,
    )
    return PlainTextResponse(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=events.csv"},
    )


# --- Statistics ---


@router.get("/statistics/trend", response_model=TrafficTrendRead)
def get_statistics_trend(
    camera_id: int = Query(...),
    start: datetime = Query(...),
    end: datetime = Query(...),
    bucket_type: str = Query(default="hourly"),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:view")),
) -> TrafficTrendRead:
    snapshots = get_traffic_trend(db, camera_id=camera_id, start=start, end=end, bucket_type=bucket_type)
    return TrafficTrendRead(
        camera_id=camera_id,
        bucket_type=bucket_type,
        snapshots=[StatisticsSnapshotRead.model_validate(s) for s in snapshots],
    )


@router.get("/statistics/summary", response_model=CameraStatisticsSummaryRead)
def get_statistics_summary(
    camera_id: int = Query(...),
    start: datetime = Query(...),
    end: datetime = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:view")),
) -> CameraStatisticsSummaryRead:
    summary = get_camera_summary(db, camera_id=camera_id, start=start, end=end)
    return CameraStatisticsSummaryRead(**summary)


@router.get("/statistics/rules", response_model=RuleEventCountListRead)
def get_statistics_rules(
    camera_ids: list[int] | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:view")),
) -> RuleEventCountListRead:
    items = get_rule_event_counts(db, camera_ids=camera_ids, start=start, end=end)
    return RuleEventCountListRead(items=[RuleEventCountRead(**item) for item in items])


@router.get("/statistics/heatmap")
def get_statistics_heatmap(
    camera_id: int = Query(...),
    start: datetime = Query(...),
    end: datetime = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:view")),
) -> dict[str, object]:
    from apps.api.events.statistics_service import get_heatmap_grid

    grid = get_heatmap_grid(db, camera_id=camera_id, start=start, end=end)
    return {"camera_id": camera_id, "grid": grid}


@router.get("/statistics/trajectories")
def get_statistics_trajectories(
    camera_id: int = Query(...),
    start: datetime = Query(...),
    end: datetime = Query(...),
    limit: int = Query(default=50, le=200),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:view")),
) -> dict[str, object]:
    from apps.api.events.statistics_service import get_trajectories

    tracks = get_trajectories(db, camera_id=camera_id, start=start, end=end, limit=limit)
    return {"camera_id": camera_id, "trajectories": tracks}


@router.post("/statistics/refresh", status_code=status.HTTP_200_OK)
def post_statistics_refresh(
    camera_id: int = Query(...),
    start: datetime = Query(...),
    end: datetime = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:manage")),
) -> dict[str, int]:
    count = refresh_statistics_for_camera(db, camera_id=camera_id, since=start, until=end)
    db.commit()
    return {"buckets_refreshed": count}


@router.post("/retroactive-analyze", status_code=status.HTTP_200_OK)
def post_retroactive_analyze(
    camera_id: int = Query(...),
    rule_id: int | None = Query(default=None),
    reset_rule_events: bool = Query(default=False),
    finalized_recordings_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("events:manage")),
) -> dict[str, int]:
    """Run behavior analysis on all existing track data for a camera."""
    result = retroactive_analyze_camera(
        db,
        camera_id=camera_id,
        rule_id=rule_id,
        reset_rule_events=reset_rule_events,
        finalized_recordings_only=finalized_recordings_only,
    )
    db.commit()
    return result
