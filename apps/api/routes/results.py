from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_edge_ingest_token, require_permission
from apps.api.results.schemas import (
    CameraResultStatusRead,
    ResultIngestBatchCreate,
    ResultIngestBatchRead,
    ResultOverlayRead,
)
from apps.api.results.service import (
    ResultIngestConflictError,
    ingest_result_batch,
    list_camera_result_statuses,
    query_camera_result_overlay,
)

router = APIRouter(prefix="/results", tags=["results"])


def _conflict(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))


@router.post("/ingest/batches", response_model=ResultIngestBatchRead, status_code=status.HTTP_202_ACCEPTED)
def post_ingest_batch(
    payload: ResultIngestBatchCreate,
    db: Session = Depends(get_db),
    _: str = Depends(require_edge_ingest_token),
) -> ResultIngestBatchRead:
    try:
        return ingest_result_batch(db, payload)
    except ResultIngestConflictError as error:
        raise _conflict(error) from error


@router.get("/statuses", response_model=list[CameraResultStatusRead])
def get_result_statuses(
    camera_ids: list[int] = Query(...),
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("realtime:view")),
) -> list[CameraResultStatusRead]:
    return list_camera_result_statuses(
        db,
        camera_ids,
        {},
        result_version_id=result_version_id,
    )


@router.get("/cameras/{camera_id}/overlay", response_model=ResultOverlayRead)
def get_camera_overlay(
    camera_id: int,
    start: datetime,
    end: datetime,
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("realtime:view")),
) -> ResultOverlayRead:
    return query_camera_result_overlay(
        db,
        camera_id,
        start=start,
        end=end,
        result_version_id=result_version_id,
    )
