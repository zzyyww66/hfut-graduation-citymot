import asyncio
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_edge_ingest_token, require_permission
from apps.api.db.models import AnalysisResultVersion, Camera
from apps.api.devices.runtime import get_ingestion_runtime_manager
from apps.api.realtime.notifier import publish_realtime_dashboard_refreshes
from apps.api.results.schemas import (
    CameraResultStatusRead,
    ResultCoverageRead,
    ResultIngestBatchCreate,
    ResultIngestBatchRead,
    ResultOverlayRead,
)
from apps.api.results.service import (
    ResultIngestConflictError,
    ingest_result_batch,
    list_camera_result_statuses,
    query_camera_result_coverage,
    query_camera_result_overlay,
)

router = APIRouter(prefix="/results", tags=["results"])
LOGGER = logging.getLogger(__name__)


def _conflict(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))


def _not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def _require_cameras_exist(db: Session, camera_ids: list[int]) -> None:
    existing_camera_ids = set(db.scalars(select(Camera.id).where(Camera.id.in_(camera_ids))).all())
    for camera_id in camera_ids:
        if camera_id not in existing_camera_ids:
            raise _not_found(f"Camera {camera_id} does not exist")


def _require_result_version_exists(db: Session, result_version_id: int | None) -> None:
    if result_version_id is None:
        return
    if db.get(AnalysisResultVersion, result_version_id) is None:
        raise _not_found(f"Result version {result_version_id} does not exist")


@router.post("/ingest/batches", response_model=ResultIngestBatchRead, status_code=status.HTTP_202_ACCEPTED)
def post_ingest_batch(
    payload: ResultIngestBatchCreate,
    db: Session = Depends(get_db),
    _: str = Depends(require_edge_ingest_token),
) -> ResultIngestBatchRead:
    try:
        response = ingest_result_batch(db, payload)
    except ResultIngestConflictError as error:
        raise _conflict(error) from error

    if response.status == "accepted":
        try:
            publish_realtime_dashboard_refreshes(response.camera_id)
        except Exception:
            LOGGER.exception(
                "Failed to publish realtime dashboard refresh for camera %s batch %s",
                response.camera_id,
                response.batch_sequence,
            )

    return response


@router.get("/statuses", response_model=list[CameraResultStatusRead])
def get_result_statuses(
    camera_ids: list[int] = Query(...),
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("realtime:view")),
) -> list[CameraResultStatusRead]:
    _require_cameras_exist(db, camera_ids)
    _require_result_version_exists(db, result_version_id)
    runtime_manager = get_ingestion_runtime_manager()
    runtime_snapshots = {
        camera_id: runtime_manager.get_result_snapshot(camera_id)
        for camera_id in camera_ids
    }
    return list_camera_result_statuses(
        db,
        camera_ids,
        runtime_snapshots,
        result_version_id=result_version_id,
    )


@router.get("/cameras/{camera_id}/overlay")
async def get_camera_overlay(
    camera_id: int,
    start: datetime,
    end: datetime,
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("realtime:view")),
) -> ResultOverlayRead:
    _require_cameras_exist(db, [camera_id])
    _require_result_version_exists(db, result_version_id)
    result = await asyncio.to_thread(
        query_camera_result_overlay,
        db,
        camera_id,
        start=start,
        end=end,
        result_version_id=result_version_id,
    )
    return JSONResponse(content=result.model_dump(mode="json"))


@router.get("/cameras/{camera_id}/coverage", response_model=ResultCoverageRead)
async def get_camera_coverage(
    camera_id: int,
    start: datetime,
    end: datetime,
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("realtime:view")),
) -> ResultCoverageRead:
    _require_cameras_exist(db, [camera_id])
    _require_result_version_exists(db, result_version_id)
    return await asyncio.to_thread(
        query_camera_result_coverage,
        db,
        camera_id,
        start=start,
        end=end,
        result_version_id=result_version_id,
    )
