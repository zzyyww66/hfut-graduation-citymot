from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_permission
from apps.api.recordings.schemas import (
    CameraRecordingStatusRead,
    RecordingGapRead,
    RecordingQueryResponse,
    RecordingSegmentRead,
)
from apps.api.recordings.service import (
    build_recording_gaps,
    ensure_camera_exists,
    get_camera_recording_status,
    list_recording_segments,
)

router = APIRouter(prefix="/recordings", tags=["recordings"])


def _not_found(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


@router.get("/statuses", response_model=list[CameraRecordingStatusRead])
def get_recording_statuses(
    camera_ids: list[int] = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> list[CameraRecordingStatusRead]:
    try:
        return [CameraRecordingStatusRead(**get_camera_recording_status(db, camera_id)) for camera_id in camera_ids]
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/cameras/{camera_id}/status", response_model=CameraRecordingStatusRead)
def get_recording_status(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> CameraRecordingStatusRead:
    try:
        return CameraRecordingStatusRead(**get_camera_recording_status(db, camera_id))
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/segments", response_model=RecordingQueryResponse)
def get_recording_segments(
    camera_id: int,
    start: datetime,
    end: datetime,
    include_expired: bool = False,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> RecordingQueryResponse:
    if start >= end:
        raise HTTPException(
            status_code=422,
            detail="start must be before end",
        )

    try:
        ensure_camera_exists(db, camera_id)
        segments = list_recording_segments(
            db,
            camera_id=camera_id,
            start=start,
            end=end,
            include_expired=include_expired,
        )
        return RecordingQueryResponse(
            camera_id=camera_id,
            segments=[RecordingSegmentRead.model_validate(segment) for segment in segments],
            gaps=[RecordingGapRead(**gap) for gap in build_recording_gaps(start=start, end=end, segments=segments)],
            status=CameraRecordingStatusRead(
                **get_camera_recording_status(db, camera_id, include_expired=include_expired)
            ),
        )
    except ValueError as error:
        raise _not_found(error) from error
