from __future__ import annotations

import contextlib
import logging
import shutil
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from apps.api.db.models import AnalysisResultVersion, Camera, HistoryExportAsset, HistoryExportJob
from apps.api.db.session import SessionLocal
from apps.api.history.export_rendering import (
    HistoryExportRenderError,
    materialize_clip_export,
    materialize_snapshot_export,
)
from apps.api.history.schemas import HistoryExportAssetRead, HistoryExportJobCreate, HistoryExportJobRead
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)
MIN_HISTORY_EXPORT_PROCESSING_STALE_SECONDS = 30


@dataclass
class _ProcessingLease:
    export_job_id: int
    user_id: int
    claim_token: datetime
    export_root: Path
    current_token: datetime = field(init=False)
    lost: bool = field(default=False, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        normalized_token = _normalize_utc(self.claim_token)
        self.claim_token = normalized_token
        self.current_token = normalized_token

    def snapshot_token(self) -> datetime:
        with self._lock:
            return self.current_token

    def advance(self, token: datetime) -> None:
        with self._lock:
            self.current_token = _normalize_utc(token)

    def mark_lost(self) -> None:
        with self._lock:
            self.lost = True

    def is_lost(self) -> bool:
        with self._lock:
            return self.lost


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _processing_stale_after() -> timedelta:
    settings = get_settings()
    return timedelta(
        seconds=max(settings.history_max_window_seconds, MIN_HISTORY_EXPORT_PROCESSING_STALE_SECONDS)
    )


def _processing_heartbeat_interval_seconds() -> float:
    return max(1.0, _processing_stale_after().total_seconds() / 3.0)


def _processing_job_is_stale(job: HistoryExportJob) -> bool:
    return datetime.now(UTC) - _normalize_utc(job.updated_at) >= _processing_stale_after()


def _next_lease_token(*, previous_token: datetime | None = None) -> datetime:
    candidate = datetime.now(UTC)
    if previous_token is None:
        return candidate

    normalized_previous = _normalize_utc(previous_token)
    if candidate <= normalized_previous:
        return normalized_previous + timedelta(microseconds=1)
    return candidate


def _lease_token_path_component(token: datetime) -> str:
    return _normalize_utc(token).strftime("%Y%m%dT%H%M%S.%fZ")


def _lease_export_root(*, export_job_id: int, claim_token: datetime) -> Path:
    return get_settings().history_exports_root / str(export_job_id) / _lease_token_path_component(claim_token)


def _prune_empty_export_parents(path: Path) -> None:
    exports_root = get_settings().history_exports_root.resolve()
    current = path.resolve()
    while current != exports_root:
        try:
            current.rmdir()
        except FileNotFoundError:
            pass
        except OSError:
            break
        current = current.parent


def _cleanup_export_artifact(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError, OSError):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink()
    _prune_empty_export_parents(path.parent)


def _cleanup_lease_export_root(export_root: Path) -> None:
    _cleanup_export_artifact(export_root)


def _cleanup_abandoned_lease_roots(
    *,
    export_job_id: int,
    keep_root: Path | None = None,
) -> None:
    export_job_root = get_settings().history_exports_root / str(export_job_id)
    if not export_job_root.exists() or not export_job_root.is_dir():
        return

    resolved_keep_root = None if keep_root is None else keep_root.resolve()
    for candidate in export_job_root.iterdir():
        if not candidate.is_dir():
            continue
        if resolved_keep_root is not None and candidate.resolve() == resolved_keep_root:
            continue
        _cleanup_export_artifact(candidate)


def _cleanup_expired_asset(asset: HistoryExportAsset) -> None:
    _cleanup_export_artifact(Path(asset.storage_path))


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


def _asset_is_expired(asset: HistoryExportAsset) -> bool:
    return asset.expires_at is not None and _normalize_utc(asset.expires_at) <= datetime.now(UTC)


def _not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def _require_cameras_exist(db: Session, camera_ids: list[int]) -> None:
    unique_camera_ids = list(dict.fromkeys(camera_ids))
    existing_camera_ids = set(db.scalars(select(Camera.id).where(Camera.id.in_(unique_camera_ids))).all())
    missing_camera_ids = [camera_id for camera_id in unique_camera_ids if camera_id not in existing_camera_ids]
    if not missing_camera_ids:
        return

    if len(missing_camera_ids) == 1:
        raise _not_found(f"Camera {missing_camera_ids[0]} does not exist")
    camera_tokens = ", ".join(str(camera_id) for camera_id in missing_camera_ids)
    raise _not_found(f"Cameras {camera_tokens} do not exist")


def _require_result_version_exists(db: Session, result_version_id: int | None) -> None:
    if result_version_id is None:
        return
    if db.get(AnalysisResultVersion, result_version_id) is None:
        raise _not_found(f"Result version {result_version_id} does not exist")


def _claim_job_for_processing(db: Session, *, job: HistoryExportJob) -> bool:
    claimed_at = _next_lease_token(previous_token=None if job.status == "pending" else job.updated_at)
    update_filters = [HistoryExportJob.id == job.id, HistoryExportJob.requested_by_user_id == job.requested_by_user_id]
    if job.status == "pending":
        update_filters.append(HistoryExportJob.status == "pending")
    else:
        update_filters.extend(
            [
                HistoryExportJob.status == "processing",
                HistoryExportJob.updated_at == job.updated_at,
            ]
        )

    result = db.execute(
        update(HistoryExportJob)
        .where(*update_filters)
        .values(
            status="processing",
            failure_reason=None,
            updated_at=claimed_at,
        )
    )
    db.commit()
    return bool(result.rowcount)


def _refresh_processing_job_lease(*, lease: _ProcessingLease) -> bool:
    with SessionLocal() as heartbeat_db:
        expected_token = lease.snapshot_token()
        refreshed_at = _next_lease_token(previous_token=expected_token)
        result = heartbeat_db.execute(
            update(HistoryExportJob)
            .where(
                HistoryExportJob.id == lease.export_job_id,
                HistoryExportJob.requested_by_user_id == lease.user_id,
                HistoryExportJob.status == "processing",
                HistoryExportJob.updated_at == expected_token,
            )
            .values(updated_at=refreshed_at)
        )
        heartbeat_db.commit()
        if result.rowcount:
            lease.advance(refreshed_at)
            return True
        return False


def _run_processing_job_heartbeat(
    *,
    lease: _ProcessingLease,
    stop_event: threading.Event,
) -> None:
    interval_seconds = _processing_heartbeat_interval_seconds()
    while not stop_event.wait(interval_seconds):
        try:
            refreshed = _refresh_processing_job_lease(lease=lease)
        except Exception:  # pragma: no cover - defensive logging path
            LOGGER.exception("Failed to refresh history export lease for job %s", lease.export_job_id)
            continue
        if not refreshed:
            lease.mark_lost()
            return


@contextlib.contextmanager
def _processing_job_heartbeat(*, lease: _ProcessingLease):
    stop_event = threading.Event()
    heartbeat_thread = threading.Thread(
        target=_run_processing_job_heartbeat,
        kwargs={
            "lease": lease,
            "stop_event": stop_event,
        },
        name=f"history-export-heartbeat-{lease.export_job_id}",
        daemon=True,
    )
    heartbeat_thread.start()
    try:
        yield
    finally:
        stop_event.set()
        heartbeat_thread.join(timeout=max(1.0, _processing_heartbeat_interval_seconds() * 2.0))
        if heartbeat_thread.is_alive():  # pragma: no cover - defensive logging path
            LOGGER.warning("History export heartbeat thread did not stop cleanly for job %s", lease.export_job_id)


def _job_to_read(
    job: HistoryExportJob,
    *,
    asset: HistoryExportAsset | None = None,
) -> HistoryExportJobRead:
    readable_asset = None if asset is None or _asset_is_expired(asset) else asset
    return HistoryExportJobRead(
        id=job.id,
        export_kind=job.export_kind,
        status=job.status,
        failure_reason=job.failure_reason,
        asset=(
            None
            if readable_asset is None
            else HistoryExportAssetRead(
                file_name=readable_asset.file_name,
                content_type=readable_asset.content_type,
                file_size_bytes=readable_asset.file_size_bytes,
                expires_at=readable_asset.expires_at,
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
    _require_cameras_exist(db, payload.camera_ids)
    _require_result_version_exists(db, payload.result_version_id)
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
    lease: _ProcessingLease,
) -> HistoryExportJob:
    failed_at = _next_lease_token(previous_token=lease.snapshot_token())
    result = db.execute(
        update(HistoryExportJob)
        .where(
            HistoryExportJob.id == job.id,
            HistoryExportJob.requested_by_user_id == job.requested_by_user_id,
            HistoryExportJob.status == "processing",
            HistoryExportJob.updated_at == lease.snapshot_token(),
        )
        .values(
            status="failed",
            failure_reason=reason,
            updated_at=failed_at,
        )
    )
    db.commit()
    if not result.rowcount:
        lease.mark_lost()
        _cleanup_lease_export_root(lease.export_root)
    else:
        _cleanup_lease_export_root(lease.export_root)
    return _get_owned_job(db, export_job_id=job.id, user_id=job.requested_by_user_id)


def _mark_job_ready(
    db: Session,
    *,
    job: HistoryExportJob,
    asset: HistoryExportAsset,
    lease: _ProcessingLease,
) -> HistoryExportJob:
    ready_at = _next_lease_token(previous_token=lease.snapshot_token())
    result = db.execute(
        update(HistoryExportJob)
        .where(
            HistoryExportJob.id == job.id,
            HistoryExportJob.requested_by_user_id == job.requested_by_user_id,
            HistoryExportJob.status == "processing",
            HistoryExportJob.updated_at == lease.snapshot_token(),
        )
        .values(
            status="ready",
            failure_reason=None,
            updated_at=ready_at,
        )
    )
    if not result.rowcount:
        db.rollback()
        lease.mark_lost()
        _cleanup_lease_export_root(lease.export_root)
        return _get_owned_job(db, export_job_id=job.id, user_id=job.requested_by_user_id)

    existing_asset = _get_asset(db, export_job_id=job.id)
    if existing_asset is None:
        db.add(asset)
    db.commit()
    return _get_owned_job(db, export_job_id=job.id, user_id=job.requested_by_user_id)


def process_history_export_job(
    db: Session,
    *,
    export_job_id: int,
    user_id: int,
) -> HistoryExportJob:
    job = _get_owned_job(db, export_job_id=export_job_id, user_id=user_id)
    if job.status in {"ready", "failed"}:
        return job

    stale_processing_job = job.status == "processing" and _processing_job_is_stale(job)
    if job.status == "processing" and not stale_processing_job:
        return job
    if stale_processing_job:
        LOGGER.warning("Recovering stale history export job %s last updated at %s", job.id, job.updated_at)

    if job.status in {"pending", "processing"}:
        claimed = _claim_job_for_processing(db, job=job)
        job = _get_owned_job(db, export_job_id=export_job_id, user_id=user_id)
        if not claimed:
            return job

    lease = _ProcessingLease(
        export_job_id=job.id,
        user_id=user_id,
        claim_token=_normalize_utc(job.updated_at),
        export_root=_lease_export_root(export_job_id=job.id, claim_token=job.updated_at),
    )
    lease.export_root.mkdir(parents=True, exist_ok=True)
    if stale_processing_job:
        _cleanup_abandoned_lease_roots(
            export_job_id=job.id,
            keep_root=lease.export_root,
        )

    try:
        with _processing_job_heartbeat(lease=lease):
            asset = (
                materialize_snapshot_export(db, job=job, export_root=lease.export_root)
                if job.export_kind == "snapshot"
                else materialize_clip_export(db, job=job, export_root=lease.export_root)
            )
    except HistoryExportRenderError as error:
        return _mark_job_failed(db, job=job, reason=str(error), lease=lease)
    except Exception as error:
        LOGGER.exception("Unexpected history export renderer failure for job %s", job.id)
        return _mark_job_failed(db, job=job, reason=str(error) or error.__class__.__name__, lease=lease)

    if lease.is_lost():
        _cleanup_lease_export_root(lease.export_root)
        return _get_owned_job(db, export_job_id=job.id, user_id=user_id)

    return _mark_job_ready(db, job=job, asset=asset, lease=lease)


def get_history_export_job(
    db: Session,
    *,
    export_job_id: int,
    user_id: int,
) -> HistoryExportJobRead:
    job = process_history_export_job(db, export_job_id=export_job_id, user_id=user_id)
    asset = _get_asset(db, export_job_id=job.id)
    if asset is not None and _asset_is_expired(asset):
        _cleanup_expired_asset(asset)
    return _job_to_read(job, asset=asset)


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
    if _asset_is_expired(asset):
        _cleanup_expired_asset(asset)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="History export asset not found")

    asset_path = Path(asset.storage_path)
    if not asset_path.exists() or not asset_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="History export asset not found")
    return asset_path, asset.content_type
