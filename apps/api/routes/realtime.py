from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_permission
from apps.api.db.models import User
from apps.api.realtime.schemas import (
    RealtimeDashboardSnapshotRead,
    RealtimeFocusStateRead,
    RealtimeFocusUpdate,
)
from apps.api.realtime.service import build_dashboard_snapshot, query_realtime_overlay, update_focus_preference
from apps.api.results.schemas import ResultOverlayRead

router = APIRouter(prefix="/realtime", tags=["realtime"])


def _not_found(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


@router.get("/dashboard", response_model=RealtimeDashboardSnapshotRead)
def get_dashboard(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("realtime:view")),
) -> RealtimeDashboardSnapshotRead:
    return build_dashboard_snapshot(db, user.id)


@router.patch("/focus", response_model=RealtimeFocusStateRead)
def patch_focus(
    payload: RealtimeFocusUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("realtime:view")),
) -> RealtimeFocusStateRead:
    try:
        return update_focus_preference(db, user_id=user.id, payload=payload)
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/cameras/{camera_id}/overlay", response_model=ResultOverlayRead)
def get_realtime_overlay(
    camera_id: int,
    start: datetime,
    end: datetime,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("realtime:view")),
) -> ResultOverlayRead:
    if start >= end:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="start must be before end")
    try:
        return query_realtime_overlay(db, camera_id=camera_id, start=start, end=end)
    except ValueError as error:
        raise _not_found(error) from error
