from datetime import datetime

from fastapi import APIRouter, Depends, Query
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
    get_camera_recording_status,
    list_recording_segments,
)

router = APIRouter(prefix="/recordings", tags=["recordings"])


@router.get("/statuses", response_model=list[CameraRecordingStatusRead])
def get_recording_statuses(
    camera_ids: list[int] = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> list[CameraRecordingStatusRead]:
    return [CameraRecordingStatusRead(**get_camera_recording_status(db, camera_id)) for camera_id in camera_ids]


@router.get("/cameras/{camera_id}/status", response_model=CameraRecordingStatusRead)
def get_recording_status(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> CameraRecordingStatusRead:
    return CameraRecordingStatusRead(**get_camera_recording_status(db, camera_id))


@router.get("/segments", response_model=RecordingQueryResponse)
def get_recording_segments(
    camera_id: int,
    start: datetime,
    end: datetime,
    include_expired: bool = False,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> RecordingQueryResponse:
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
        status=CameraRecordingStatusRead(**get_camera_recording_status(db, camera_id)),
    )
