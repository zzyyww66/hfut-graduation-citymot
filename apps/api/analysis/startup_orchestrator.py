from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.analysis.binding_service import sync_stream_session_analysis_binding
from apps.api.analysis.demo_cache import canonical_demo_cache_slug, validate_demo_cache_package
from apps.api.analysis.service import create_auto_startup_analysis_job
from apps.api.db.models import AnalysisResultVersion, Camera, StreamSession
from apps.api.results.package import ReplayDatasetManifestError, load_replay_dataset_manifest
from apps.api.results.service import CANONICAL_REALTIME_RESULT_VERSION_SLUG, ensure_analysis_result_version
from apps.api.settings import FIXED_DEMO_CACHE_CAMERA_IDS, get_settings

StartupSourceKind = Literal["replay_dataset", "demo_cache", "live_analysis"]


@dataclass(frozen=True, slots=True)
class StartupResolution:
    source_kind: StartupSourceKind
    result_version_id: int
    analysis_job_id: int | None


def _resolve_replay_dataset_result_version(
    db: Session,
    *,
    camera: Camera,
) -> AnalysisResultVersion | None:
    settings = get_settings()
    try:
        manifest = load_replay_dataset_manifest(settings.result_manifest_path)
    except ReplayDatasetManifestError:
        return None

    channel = manifest.channels_by_camera_slug.get(camera.slug)
    if channel is None or not channel.result_path.exists():
        return None

    return ensure_analysis_result_version(
        db,
        source_type="realtime",
        result_version_slug=CANONICAL_REALTIME_RESULT_VERSION_SLUG,
    )


def _resolve_fixed_demo_cache_result_version(
    db: Session,
    *,
    camera: Camera,
) -> AnalysisResultVersion | None:
    settings = get_settings()
    if not settings.demo_cache_enabled:
        return None
    if camera.slug not in FIXED_DEMO_CACHE_CAMERA_IDS:
        return None
    if camera.slug not in settings.demo_cache_camera_ids:
        return None

    candidate = db.scalar(
        select(AnalysisResultVersion)
        .where(AnalysisResultVersion.slug == canonical_demo_cache_slug(camera.slug))
        .order_by(AnalysisResultVersion.id.desc())
    )
    if candidate is None:
        return None

    package = validate_demo_cache_package(
        db,
        camera_id=camera.id,
        camera_slug=camera.slug,
    )
    if package is None:
        return None
    return candidate


def resolve_startup_resolution(
    db: Session,
    *,
    camera: Camera,
    stream_session: StreamSession,
) -> StartupResolution:
    replay_dataset = _resolve_replay_dataset_result_version(db, camera=camera)
    if replay_dataset is not None:
        return StartupResolution(
            source_kind="replay_dataset",
            result_version_id=int(replay_dataset.id),
            analysis_job_id=None,
        )

    demo_cache = _resolve_fixed_demo_cache_result_version(db, camera=camera)
    if demo_cache is not None:
        return StartupResolution(
            source_kind="demo_cache",
            result_version_id=int(demo_cache.id),
            analysis_job_id=None,
        )

    auto_job = create_auto_startup_analysis_job(
        db,
        camera_id=int(camera.id),
        camera_slug=camera.slug,
        stream_session_id=int(stream_session.id),
    )
    return StartupResolution(
        source_kind="live_analysis",
        result_version_id=int(auto_job.target_result_version.id),
        analysis_job_id=int(auto_job.id),
    )


def apply_startup_resolution(
    db: Session,
    *,
    stream_session: StreamSession,
    resolution: StartupResolution,
) -> None:
    binding_source = {
        "replay_dataset": "replay_dataset",
        "demo_cache": "demo_fixed_camera",
        "live_analysis": "auto_startup",
    }[resolution.source_kind]
    binding_status = "ready_with_overlay" if resolution.analysis_job_id is None else "starting_analysis"
    active_analysis_job_id = resolution.analysis_job_id if resolution.analysis_job_id is not None else None

    sync_stream_session_analysis_binding(
        db,
        stream_session=stream_session,
        active_result_version_id=resolution.result_version_id,
        active_analysis_job_id=active_analysis_job_id,
        binding_source=binding_source,
        binding_status=binding_status,
        failure_stage=None,
        failure_reason=None,
    )


def orchestrate_startup_analysis(
    db: Session,
    *,
    camera: Camera,
    stream_session: StreamSession,
) -> StartupResolution:
    resolution = resolve_startup_resolution(
        db,
        camera=camera,
        stream_session=stream_session,
    )
    apply_startup_resolution(
        db,
        stream_session=stream_session,
        resolution=resolution,
    )
    return resolution


__all__ = [
    "StartupResolution",
    "StartupSourceKind",
    "apply_startup_resolution",
    "orchestrate_startup_analysis",
    "resolve_startup_resolution",
]
