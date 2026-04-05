from __future__ import annotations

import fcntl
import json
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from apps.api.db.models import (
    AnalysisJob,
    AnalysisResultVersion,
    Camera,
    FrameResult,
    ResultIngestBatch,
    TrackObservation,
    TrackPoint,
)
from apps.api.results.package import ReplayDatasetManifestError, load_replay_dataset_manifest
from apps.api.settings import FIXED_DEMO_CACHE_CAMERA_IDS, get_settings


@dataclass(frozen=True)
class DemoCachePackage:
    camera_slug: str
    package_root: Path
    manifest_path: Path
    result_path: Path


def _load_manifest_metadata(manifest_path: Path) -> dict[str, object] | None:
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None

    if not isinstance(payload, dict):
        return None
    return payload


def canonical_demo_cache_slug(camera_slug: str) -> str:
    return f"{camera_slug}-demo-cache"


def demo_cache_root_for_camera(*, camera_slug: str) -> Path:
    settings = get_settings()
    return settings.results_root.parent / "cache" / camera_slug


def _demo_cache_lock_path_for_camera(*, camera_slug: str) -> Path:
    return demo_cache_root_for_camera(camera_slug=camera_slug).parent / ".locks" / f"{camera_slug}.lock"


@contextmanager
def _locked_demo_cache_camera(*, camera_slug: str) -> Iterator[None]:
    lock_path = _demo_cache_lock_path_for_camera(camera_slug=camera_slug)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def is_demo_cache_eligible(*, camera_slug: str) -> bool:
    settings = get_settings()
    return (
        settings.demo_cache_enabled
        and camera_slug in FIXED_DEMO_CACHE_CAMERA_IDS
        and camera_slug in settings.demo_cache_camera_ids
    )


def validate_demo_cache_package(
    db: Session,
    *,
    camera_id: int,
    camera_slug: str,
    result_version_id: int | None = None,
) -> DemoCachePackage | None:
    resolved_result_version_id = result_version_id
    expected_result_version_slug: str | None = None
    if resolved_result_version_id is None:
        resolved_result_version_id = db.scalar(
            select(AnalysisResultVersion.id).where(
                AnalysisResultVersion.slug == canonical_demo_cache_slug(camera_slug)
            )
        )
        if resolved_result_version_id is None:
            return None
    else:
        expected_result_version_slug = db.scalar(
            select(AnalysisResultVersion.slug).where(AnalysisResultVersion.id == resolved_result_version_id)
        )
        if expected_result_version_slug is None:
            return None

    frame_exists = db.scalar(
        select(FrameResult.id)
        .where(
            FrameResult.analysis_result_version_id == resolved_result_version_id,
            FrameResult.camera_id == camera_id,
        )
        .limit(1)
    )
    if frame_exists is None:
        return None

    package_root = demo_cache_root_for_camera(camera_slug=camera_slug)
    manifest_path = package_root / "manifest.json"
    manifest_payload = _load_manifest_metadata(manifest_path)
    if manifest_payload is None:
        return None
    if expected_result_version_slug is not None:
        source_metadata = manifest_payload.get("source_metadata")
        if not isinstance(source_metadata, dict):
            return None
        materialized_from_slug = source_metadata.get("materialized_from_result_version_slug")
        if materialized_from_slug != expected_result_version_slug:
            return None
    try:
        manifest = load_replay_dataset_manifest(manifest_path)
    except ReplayDatasetManifestError:
        return None

    channel = manifest.channels_by_camera_slug.get(camera_slug)
    if channel is None or not channel.result_path.exists():
        return None

    return DemoCachePackage(
        camera_slug=camera_slug,
        package_root=package_root,
        manifest_path=manifest_path,
        result_path=channel.result_path,
    )


def materialize_demo_cache_package(
    db: Session,
    *,
    camera_id: int,
    result_version_id: int,
) -> Path:
    camera = db.get(Camera, camera_id)
    version = db.get(AnalysisResultVersion, result_version_id)
    if camera is None or version is None:
        raise ValueError("Camera or result version does not exist")

    frame_rows = db.scalars(
        select(FrameResult)
        .where(
            FrameResult.analysis_result_version_id == result_version_id,
            FrameResult.camera_id == camera_id,
        )
        .order_by(
            asc(FrameResult.absolute_timestamp),
            asc(FrameResult.source_frame_index),
            asc(FrameResult.id),
        )
    ).all()
    if not frame_rows:
        raise ValueError(f"Result version {result_version_id} has no frame coverage for camera {camera.slug}")

    frame_ids = [frame.id for frame in frame_rows]
    track_rows = db.scalars(
        select(TrackObservation)
        .where(TrackObservation.frame_result_id.in_(frame_ids))
        .order_by(
            asc(TrackObservation.frame_result_id),
            asc(TrackObservation.track_id),
            asc(TrackObservation.id),
        )
    ).all()
    track_points = db.scalars(
        select(TrackPoint)
        .where(
            TrackPoint.analysis_result_version_id == result_version_id,
            TrackPoint.camera_id == camera_id,
        )
        .order_by(
            asc(TrackPoint.absolute_timestamp),
            asc(TrackPoint.track_id),
            asc(TrackPoint.id),
        )
    ).all()
    ingest_batch = db.scalar(
        select(ResultIngestBatch)
        .where(
            ResultIngestBatch.analysis_result_version_id == result_version_id,
            ResultIngestBatch.camera_id == camera_id,
        )
        .order_by(asc(ResultIngestBatch.id))
    )
    if ingest_batch is None:
        raise ValueError(f"Result version {result_version_id} is missing ingest batch metadata")

    final_root = demo_cache_root_for_camera(camera_slug=camera.slug)
    final_root.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix=f"phase8-demo-cache-{camera.slug}-", dir=final_root.parent) as staging_dir:
        staging_root = Path(staging_dir)
        results_root = staging_root / "results"
        results_root.mkdir(parents=True, exist_ok=True)

        manifest_path = staging_root / "manifest.json"
        result_path = results_root / f"{camera.slug}.jsonl"

        track_rows_by_frame_id: dict[int, list[TrackObservation]] = {}
        for track_row in track_rows:
            track_rows_by_frame_id.setdefault(track_row.frame_result_id, []).append(track_row)

        point_rows_by_key = {
            (point.absolute_timestamp, point.track_id): point
            for point in track_points
        }

        manifest_payload = {
            "dataset_slug": canonical_demo_cache_slug(camera.slug),
            "dataset_start_at": ingest_batch.dataset_started_at.isoformat().replace("+00:00", "Z"),
            "channels": [
                {
                    "camera_slug": camera.slug,
                    "video_relpath": f"videos/{camera.slug}.mp4",
                    "result_relpath": f"results/{camera.slug}.jsonl",
                    "offset_ms": 0,
                }
            ],
            "source_metadata": {
                "analysis_origin": "auto_startup",
                "materialized_from_result_version_slug": version.slug,
            },
        }

        result_lines: list[str] = []
        for frame_row in frame_rows:
            result_lines.append(
                json.dumps(
                    {
                        "frame_index": frame_row.source_frame_index,
                        "frame_timestamp_ms": frame_row.source_timestamp_ms,
                        "detections": frame_row.raw_detections or [],
                        "tracks": [
                            {
                                "track_id": track.track_id,
                                "bbox": [track.bbox_x1, track.bbox_y1, track.bbox_x2, track.bbox_y2],
                                "score": track.score,
                                "class_id": track.class_id,
                            }
                            for track in track_rows_by_frame_id.get(frame_row.id, [])
                        ],
                        "track_points": [
                            {
                                "track_id": track.track_id,
                                "anchor_x": point_rows_by_key[(frame_row.absolute_timestamp, track.track_id)].anchor_x,
                                "anchor_y": point_rows_by_key[(frame_row.absolute_timestamp, track.track_id)].anchor_y,
                            }
                            for track in track_rows_by_frame_id.get(frame_row.id, [])
                            if (frame_row.absolute_timestamp, track.track_id) in point_rows_by_key
                        ],
                        "events": frame_row.raw_events or [],
                    },
                    separators=(",", ":"),
                )
            )

        manifest_path.write_text(json.dumps(manifest_payload, separators=(",", ":")), encoding="utf-8")
        result_path.write_text("\n".join(result_lines) + "\n", encoding="utf-8")

        if final_root.exists():
            shutil.rmtree(final_root)
        shutil.move(str(staging_root), str(final_root))

    package = validate_demo_cache_package(
        db,
        camera_id=camera.id,
        camera_slug=camera.slug,
        result_version_id=result_version_id,
    )
    if package is None:
        raise ValueError(f"Materialized demo cache for {camera.slug} did not validate")

    return package.package_root


def _set_materialized_demo_cache_version_slug(
    *,
    camera_slug: str,
    materialized_from_result_version_slug: str,
) -> None:
    manifest_path = demo_cache_root_for_camera(camera_slug=camera_slug) / "manifest.json"
    manifest_payload = _load_manifest_metadata(manifest_path)
    if manifest_payload is None:
        raise ValueError(f"Materialized demo cache manifest for {camera_slug} is missing or invalid")

    source_metadata = manifest_payload.get("source_metadata")
    if not isinstance(source_metadata, dict):
        raise ValueError(f"Materialized demo cache manifest for {camera_slug} is missing source metadata")

    source_metadata["materialized_from_result_version_slug"] = materialized_from_result_version_slug
    manifest_path.write_text(json.dumps(manifest_payload, separators=(",", ":")), encoding="utf-8")


def publish_auto_startup_demo_cache(db: Session, *, job_id: int) -> bool:
    job = db.get(AnalysisJob, job_id)
    if job is None or job.job_type != "auto_startup" or job.status != "succeeded":
        return False
    if job.primary_camera_id is None or job.target_result_version_id is None:
        return False

    camera = db.get(Camera, job.primary_camera_id)
    target_version = db.get(AnalysisResultVersion, job.target_result_version_id)
    if camera is None or target_version is None:
        return False
    if not is_demo_cache_eligible(camera_slug=camera.slug):
        return False

    with _locked_demo_cache_camera(camera_slug=camera.slug):
        db.expire_all()
        job = db.get(AnalysisJob, job_id)
        if job is None or job.job_type != "auto_startup" or job.status != "succeeded":
            return False
        if job.primary_camera_id is None or job.target_result_version_id is None:
            return False

        camera = db.get(Camera, job.primary_camera_id)
        target_version = db.get(AnalysisResultVersion, job.target_result_version_id)
        if camera is None or target_version is None:
            return False
        if not is_demo_cache_eligible(camera_slug=camera.slug):
            return False

        canonical_slug = canonical_demo_cache_slug(camera.slug)
        existing_canonical_version = db.scalar(
            select(AnalysisResultVersion)
            .where(AnalysisResultVersion.slug == canonical_slug)
            .order_by(AnalysisResultVersion.id.desc())
        )
        if existing_canonical_version is not None and existing_canonical_version.id != target_version.id:
            return False
        if target_version.slug == canonical_slug:
            return False

        materialize_demo_cache_package(
            db,
            camera_id=camera.id,
            result_version_id=target_version.id,
        )

        original_slug = target_version.slug
        target_version.slug = canonical_slug
        target_version.display_name = f"{camera.name} Demo Cache"
        db.add(target_version)
        try:
            db.flush()
            _set_materialized_demo_cache_version_slug(
                camera_slug=camera.slug,
                materialized_from_result_version_slug=canonical_slug,
            )
            published_package = validate_demo_cache_package(
                db,
                camera_id=camera.id,
                camera_slug=camera.slug,
                result_version_id=target_version.id,
            )
            if published_package is None:
                raise ValueError(f"Published demo cache for {camera.slug} did not validate")
            db.commit()
        except Exception:
            db.rollback()
            _set_materialized_demo_cache_version_slug(
                camera_slug=camera.slug,
                materialized_from_result_version_slug=original_slug,
            )
            raise
        return True
