from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models import HistoryExportAsset, HistoryExportJob
from apps.api.history.export_rendering import (
    HistoryExportRenderError,
    materialize_clip_export,
    materialize_snapshot_export,
)
from apps.api.history.schemas import HistoryExportAssetRead, HistoryExportJobCreate, HistoryExportJobRead
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)
MIN_HISTORY_EXPORT_PROCESSING_STALE_SECONDS = 30


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _processing_stale_after() -> timedelta:
    settings = get_settings()
    return timedelta(
        seconds=max(settings.history_max_window_seconds, MIN_HISTORY_EXPORT_PROCESSING_STALE_SECONDS)
    )


def _processing_job_is_stale(job: HistoryExportJob) -> bool:
    return datetime.now(UTC) - _normalize_utc(job.updated_at) >= _processing_stale_after()


def _get_owned_job(db: Session, *, export_job_id: int, user_id: int) -> HistoryExportJob:
    job = db.get(HistoryExportJob, export_job_id)
    if job is None or job.requested_by_user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="History export job not found")
    return job


def _get_asset(db: Session, *, export_job_id: int) -> HistoryExportAsset | None:
    return db.scalar(
        select(HistoryExportAsset)
        .where(HistoryExportAsset.export_job_id == export_job_id)
        .order_by(HistoryExportAsset.id.asc())
    )


def _job_to_read(
    job: HistoryExportJob,
    *,
    asset: HistoryExportAsset | None = None,
) -> HistoryExportJobRead:
    return HistoryExportJobRead(
        id=job.id,
        export_kind=job.export_kind,
        status=job.status,
        failure_reason=job.failure_reason,
        asset=(
            None
            if asset is None
            else HistoryExportAssetRead(
                file_name=asset.file_name,
                content_type=asset.content_type,
                file_size_bytes=asset.file_size_bytes,
                expires_at=asset.expires_at,
            )
        ),
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def create_history_export_job(
    db: Session,
    *,
    user_id: int,
    payload: HistoryExportJobCreate,
) -> HistoryExportJobRead:
    job = HistoryExportJob(
        requested_by_user_id=user_id,
        export_kind=payload.export_kind,
        primary_camera_id=payload.primary_camera_id,
        requested_camera_ids=payload.camera_ids,
        anchor_at=payload.anchor_at,
        window_start=payload.window_start,
        window_end=payload.window_end,
        include_overlays=payload.include_overlays,
        result_version_id=payload.result_version_id,
        status="pending",
        failure_reason=None,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return _job_to_read(job)


def _mark_job_failed(
    db: Session,
    *,
    job: HistoryExportJob,
    reason: str,
) -> HistoryExportJob:
    job.status = "failed"
    job.failure_reason = reason
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def process_history_export_job(
    db: Session,
    *,
    export_job_id: int,
    user_id: int,
) -> HistoryExportJob:
    job = _get_owned_job(db, export_job_id=export_job_id, user_id=user_id)
    if job.status in {"ready", "failed"}:
        return job
    if job.status == "processing":
        if not _processing_job_is_stale(job):
            return job
        LOGGER.warning("Recovering stale history export job %s last updated at %s", job.id, job.updated_at)

    if job.status in {"pending", "processing"}:
        job.status = "processing"
        job.failure_reason = None
        db.add(job)
        db.commit()
        db.refresh(job)

    export_root = get_settings().history_exports_root / str(job.id)
    export_root.mkdir(parents=True, exist_ok=True)

    try:
        asset = (
            materialize_snapshot_export(db, job=job, export_root=export_root)
            if job.export_kind == "snapshot"
            else materialize_clip_export(db, job=job, export_root=export_root)
        )
    except HistoryExportRenderError as error:
        return _mark_job_failed(db, job=job, reason=str(error))
    except Exception as error:
        LOGGER.exception("Unexpected history export renderer failure for job %s", job.id)
        return _mark_job_failed(db, job=job, reason=str(error) or error.__class__.__name__)

    existing_asset = _get_asset(db, export_job_id=job.id)
    if existing_asset is None:
        db.add(asset)
    job.status = "ready"
    job.failure_reason = None
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def get_history_export_job(
    db: Session,
    *,
    export_job_id: int,
    user_id: int,
) -> HistoryExportJobRead:
    job = process_history_export_job(db, export_job_id=export_job_id, user_id=user_id)
    return _job_to_read(job, asset=_get_asset(db, export_job_id=job.id))


def resolve_history_export_asset(
    db: Session,
    *,
    export_job_id: int,
    user_id: int,
) -> tuple[Path, str]:
    job = _get_owned_job(db, export_job_id=export_job_id, user_id=user_id)
    if job.status != "ready":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="History export asset is not ready")

    asset = _get_asset(db, export_job_id=export_job_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="History export asset not found")

    asset_path = Path(asset.storage_path)
    if not asset_path.exists() or not asset_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="History export asset not found")
    return asset_path, asset.content_type
