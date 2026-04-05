# Phase 8 Demo Cache Materialization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Automatically solidify the first successful `auto_startup` analysis for `demo-01` through `demo-14` into a canonical `<camera-slug>-demo-cache` result version plus a durable disk cache package, then reuse that cache on later demonstrations without rerunning BoxMOT.

**Architecture:** Keep the database as the official runtime source of truth and add a focused demo-cache publication layer on top of the existing Phase 8 auto-startup flow. A new analysis-side helper writes a Phase 5-style cache package under `runtime/demo/cache/<camera-slug>/`, validates it, and only then publishes the canonical `<camera-slug>-demo-cache` slug; bootstrap then treats fixed demo cache as a hit only when both the canonical result version and the disk package are valid.

**Tech Stack:** FastAPI, SQLAlchemy, Pydantic, pytest, JSON result packaging, existing Phase 5 manifest loader

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-04-04-phase-8-demo-cache-materialization-design.md`

**Target slice:** `Phase 8 Demo Cache Materialization`

**Locked requirements:**

- The feature applies only to the fixed 14 demonstration cameras `demo-01` through `demo-14`.
- Demo reuse matches by fixed camera identity only, not by file hash, path similarity, or media fingerprinting.
- The database remains the formal runtime source of truth for overlays, history, and active result-version selection.
- The disk cache exists to accelerate and stabilize the demonstration workflow; it is not the primary read path for `/realtime` or `/history`.
- On the first successful automatic analysis for an eligible demo camera, the system should automatically materialize a reusable fixed demo cache without requiring a manual export step.
- Later session startup should continue using the existing fixed demo-cache bootstrap branch, but only when the canonical demo-cache result is backed by a valid on-disk cache artifact.
- Publishing the canonical fixed demo cache must be atomic from the product point of view:
  - the system must not expose `<camera-slug>-demo-cache` as reusable if the disk cache artifact is missing or incomplete
  - partial export state must remain invisible to the fixed demo-cache bootstrap path
- This slice does not need to support reconstructing all database state from disk after a database wipe.
- The first successful automatic analysis for `demo-01` through `demo-14` produces a reusable fixed demo cache automatically.
- The resulting cache is represented in both places:
  - a canonical database result version with slug `<camera-slug>-demo-cache`
  - a durable disk artifact under a deterministic cache root for that camera
- Subsequent startup for those demo cameras can keep using the existing fixed demo-cache lookup path.
- Fixed demo-cache lookup must only succeed when both of the following are true:
  - the canonical `<camera-slug>-demo-cache` result version exists and has frame coverage
  - the corresponding disk cache artifact exists and is structurally valid
- Before a fixed demo cache is considered reusable, validation must confirm at least:
  - `manifest.json` exists
  - the manifest contains the expected camera slug entry
  - the referenced JSONL file exists under the cache directory
  - the package root does not escape the expected cache location
  - the canonical result version still has frame coverage in the database
- If cache materialization fails after a successful analysis run, the current session still remains usable with its successful realtime result, but the fixed demo cache is not published.
- Non-demo cameras must remain completely unaffected by this feature.
- For the first implementation slice, automatic cache materialization is one-way: if no canonical cache exists yet, first successful `auto_startup` creates it; if a canonical cache already exists, later successful runs do not overwrite it automatically.
- If bootstrap sees a canonical fixed demo-cache version but the disk package is missing or invalid:
  - the fixed demo-cache path is treated as a miss, not a hit
  - startup falls back to reusable realtime or `auto_startup`
  - the UI should not claim fixed-cache readiness
- Non-demo cameras must remain completely unaffected by this feature.

**Locked non-goals:**

- generic cache materialization for non-demo cameras
- content-based or hash-based cache identity
- a new user-facing admin workflow for exporting demo cache manually
- a manual "rebuild demo cache" operation
- replacing database-backed overlay queries with direct disk reads
- automatic database restoration from disk cache after a database reset
- cache pruning or cache version rotation
- free-form detector, tracker, or ReID selection in the UI

## File Structure

### Demo-cache export and validation

- Create: `apps/api/analysis/demo_cache.py`
  Responsibility: hold canonical slug helpers, disk-root helpers, package export, package validation, and post-success demo-cache publication orchestration.
- Create: `tests/system/test_analysis_demo_cache.py`
  Responsibility: cover deterministic cache-root resolution, package export shape, validation success/failure, and “publish only after valid export” rules.

### Startup bootstrap and worker publication

- Modify: `apps/api/analysis/bootstrap.py`
  Responsibility: require both database coverage and a valid disk package before treating `<camera-slug>-demo-cache` as a fixed-cache hit.
- Modify: `apps/api/analysis/worker.py`
  Responsibility: after an `auto_startup` success is safely committed, attempt demo-cache materialization for eligible cameras in a separate best-effort path that never downgrades a successful session.
- Modify: `tests/system/test_stream_sessions.py`
  Responsibility: verify fixed-cache hit requires a valid disk package, misses cleanly when the package is absent or broken, and preserves the existing non-demo bootstrap behavior.
- Modify: `tests/system/test_results_service.py`
  Responsibility: verify `auto_startup` success publishes the canonical demo cache and that export failure does not downgrade the active session.

### Docs and runtime contract

- Modify: `README.md`
  Responsibility: document that the first successful `auto_startup` run for an eligible demo camera materializes `runtime/demo/cache/<camera-slug>/` and promotes the canonical `<camera-slug>-demo-cache`.
- Modify: `tests/system/test_runtime_files.py`
  Responsibility: freeze the new README contract for automatic demo-cache materialization.

## Task 1: Add Demo Cache Export and Validation Helpers

**Files:**
- Create: `apps/api/analysis/demo_cache.py`
- Create: `tests/system/test_analysis_demo_cache.py`

- [ ] **Step 1: Write the failing demo-cache helper tests**

```python
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from apps.api.analysis import demo_cache
from apps.api.db.models import AnalysisResultVersion, Camera, EdgeNode, FrameResult, ResultIngestBatch, StreamSession, TrackObservation, TrackPoint
from apps.api.db.session import SessionLocal
from apps.api.settings import get_settings


def test_demo_cache_root_and_slug_are_deterministic(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01", "demo-02"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

    assert demo_cache.demo_cache_root_for_camera(camera_slug="demo-01") == (
        tmp_path / "runtime/demo/cache/demo-01"
    )
    assert demo_cache.canonical_demo_cache_slug("demo-01") == "demo-01-demo-cache"
    assert demo_cache.is_demo_cache_eligible(camera_slug="demo-01") is True
    assert demo_cache.is_demo_cache_eligible(camera_slug="demo-15") is False
    assert demo_cache.is_demo_cache_eligible(camera_slug="lab-cam-01") is False


def test_materialize_demo_cache_package_writes_phase5_style_manifest_and_jsonl(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="demo-node", name="Demo Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="demo-01.mp4",
        )
        result_version = AnalysisResultVersion(
            slug="realtime-demo-01-session-21",
            source_type="realtime",
            display_name="Realtime Demo 01 Session 21",
            is_active=True,
        )
        session.add_all([edge_node, camera, result_version])
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "demo-01.mp4"},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=result_version.id,
            active_analysis_job_id=None,
        )
        session.add(stream_session)
        session.flush()

        batch = ResultIngestBatch(
            analysis_result_version_id=result_version.id,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            dataset_slug="realtime-demo-01-session-21",
            batch_sequence=1,
            payload_checksum="phase8-demo-cache",
            dataset_started_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(batch)
        session.flush()

        frame = FrameResult(
            analysis_result_version_id=result_version.id,
            ingest_batch_id=batch.id,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            dataset_slug=batch.dataset_slug,
            source_frame_index=1,
            source_timestamp_ms=0,
            absolute_timestamp=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
            alignment_status="aligned",
            raw_detections=[],
            raw_events=[],
        )
        session.add(frame)
        session.flush()
        session.add(
            TrackObservation(
                frame_result_id=frame.id,
                track_id=44,
                class_id=0,
                score=0.91,
                bbox_x1=10.0,
                bbox_y1=20.0,
                bbox_x2=30.0,
                bbox_y2=40.0,
            )
        )
        session.add(
            TrackPoint(
                analysis_result_version_id=result_version.id,
                camera_id=camera.id,
                stream_session_id=stream_session.id,
                track_id=44,
                absolute_timestamp=frame.absolute_timestamp,
                anchor_x=20.0,
                anchor_y=30.0,
            )
        )
        session.commit()

        package_root = demo_cache.materialize_demo_cache_package(
            session,
            camera_id=camera.id,
            result_version_id=result_version.id,
        )

    manifest_path = package_root / "manifest.json"
    result_path = package_root / "results" / "demo-01.jsonl"
    assert manifest_path.exists()
    assert result_path.exists()
    manifest_text = manifest_path.read_text(encoding="utf-8")
    result_text = result_path.read_text(encoding="utf-8")
    assert '"camera_slug": "demo-01"' in manifest_text
    assert '"result_relpath": "results/demo-01.jsonl"' in manifest_text
    assert '"track_id": 44' in result_text


def test_validate_demo_cache_package_rejects_missing_broken_or_uncovered_package(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))

    with SessionLocal() as session:
        missing = demo_cache.validate_demo_cache_package(
            session,
            camera_id=999,
            camera_slug="demo-01",
            result_version_id=999,
        )
        assert missing is None

        edge_node = EdgeNode(slug="broken-node", name="Broken Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="demo-01.mp4",
        )
        result_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, result_version])
        session.commit()

    broken_root = tmp_path / "runtime/demo/cache/demo-01"
    broken_root.mkdir(parents=True, exist_ok=True)
    (broken_root / "manifest.json").write_text(
        json.dumps(
            {
                "manifest": {
                    "dataset_slug": "broken",
                    "dataset_start_at": "2026-04-04T08:00:00Z",
                    "channels": [
                        {
                            "camera_slug": "demo-01",
                            "video_relpath": "../outside.mp4",
                            "result_relpath": "results/demo-01.jsonl",
                            "offset_ms": 0,
                        }
                    ],
                }
            }
        ),
        encoding="utf-8",
    )

    with SessionLocal() as session:
        assert (
            demo_cache.validate_demo_cache_package(
                session,
                camera_id=1,
                camera_slug="demo-01",
                result_version_id=1,
            )
            is None
        )
```

- [ ] **Step 2: Run the helper tests and verify they fail**

Run:

```bash
uv run pytest tests/system/test_analysis_demo_cache.py -v
```

Expected: FAIL because `apps.api.analysis.demo_cache` does not exist yet.

- [ ] **Step 3: Write the minimal helper implementation**

```python
# apps/api/analysis/demo_cache.py
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import asc, select
from sqlalchemy.orm import Session

from apps.api.db.models import AnalysisResultVersion, Camera, FrameResult, ResultIngestBatch, TrackObservation, TrackPoint
from apps.api.results.package import ReplayDatasetManifestError, load_replay_dataset_manifest
from apps.api.settings import FIXED_DEMO_CACHE_CAMERA_IDS, get_settings


@dataclass(frozen=True)
class DemoCachePackage:
    camera_slug: str
    package_root: Path
    manifest_path: Path
    result_path: Path


def canonical_demo_cache_slug(camera_slug: str) -> str:
    return f"{camera_slug}-demo-cache"


def demo_cache_root_for_camera(*, camera_slug: str) -> Path:
    settings = get_settings()
    return settings.results_root.parent / "cache" / camera_slug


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
    result_version_id: int,
) -> DemoCachePackage | None:
    frame_exists = db.scalar(
        select(FrameResult.id)
        .where(
            FrameResult.analysis_result_version_id == result_version_id,
            FrameResult.camera_id == camera_id,
        )
        .limit(1)
    )
    if frame_exists is None:
        return None

    package_root = demo_cache_root_for_camera(camera_slug=camera_slug)
    manifest_path = package_root / "manifest.json"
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
        .order_by(asc(FrameResult.absolute_timestamp), asc(FrameResult.source_frame_index), asc(FrameResult.id))
    ).all()
    if not frame_rows:
        raise ValueError(f"Result version {result_version_id} has no frame coverage for camera {camera.slug}")

    frame_ids = [frame.id for frame in frame_rows]
    track_rows = db.scalars(
        select(TrackObservation)
        .where(TrackObservation.frame_result_id.in_(frame_ids))
        .order_by(asc(TrackObservation.frame_result_id), asc(TrackObservation.track_id), asc(TrackObservation.id))
    ).all()
    track_points = db.scalars(
        select(TrackPoint)
        .where(
            TrackPoint.analysis_result_version_id == result_version_id,
            TrackPoint.camera_id == camera_id,
        )
        .order_by(asc(TrackPoint.absolute_timestamp), asc(TrackPoint.track_id), asc(TrackPoint.id))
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
            "manifest": {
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
            },
        }
        result_lines = []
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
                                "anchor": (
                                    [
                                        point_rows_by_key[(frame_row.absolute_timestamp, track.track_id)].anchor_x,
                                        point_rows_by_key[(frame_row.absolute_timestamp, track.track_id)].anchor_y,
                                    ]
                                    if (frame_row.absolute_timestamp, track.track_id) in point_rows_by_key
                                    else None
                                ),
                            }
                            for track in track_rows_by_frame_id.get(frame_row.id, [])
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
```

- [ ] **Step 4: Run the helper tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_analysis_demo_cache.py -v
```

Expected: PASS

- [ ] **Step 5: Commit the helper module**

```bash
git add apps/api/analysis/demo_cache.py tests/system/test_analysis_demo_cache.py
git commit -m "feat: add demo cache materialization helpers"
```

## Task 2: Require a Valid Disk Package Before Fixed Demo Cache Can Hit

**Files:**
- Modify: `apps/api/analysis/bootstrap.py`
- Modify: `tests/system/test_stream_sessions.py`

- [ ] **Step 1: Extend the fixed-cache bootstrap tests**

Keep the existing
`test_bootstrap_stream_session_analysis_reuses_current_active_monitoring_result_before_creating_auto_job`
in the targeted run as the non-demo regression guard for this slice.

```python
import json

from apps.api.analysis import demo_cache


def test_start_stream_session_binds_fixed_demo_cache_without_creating_auto_job(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-cache.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="demo-cache-node", name="Demo Cache Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, cache_version])
        session.flush()
        cache_stream_session = StreamSession(
            camera_id=camera.id,
            status="stopped",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="demo_fixed_camera",
            active_result_version_id=cache_version.id,
            active_analysis_job_id=None,
            stopped_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
        )
        session.add(cache_stream_session)
        session.flush()

        ingest_batch = ResultIngestBatch(
            analysis_result_version_id=cache_version.id,
            camera_id=camera.id,
            stream_session_id=cache_stream_session.id,
            dataset_slug="demo-cache-session-01",
            batch_sequence=1,
            payload_checksum="demo-cache-checksum",
            dataset_started_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(ingest_batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=cache_version.id,
                ingest_batch_id=ingest_batch.id,
                camera_id=camera.id,
                stream_session_id=cache_stream_session.id,
                dataset_slug="demo-cache-session-01",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        session.flush()

        cache_root = demo_cache.demo_cache_root_for_camera(camera_slug="demo-01")
        (cache_root / "videos").mkdir(parents=True, exist_ok=True)
        (cache_root / "results").mkdir(parents=True, exist_ok=True)
        (cache_root / "videos" / "demo-01.mp4").write_bytes(b"")
        (cache_root / "manifest.json").write_text(
            json.dumps(
                {
                    "manifest": {
                        "dataset_slug": "demo-01-cache",
                        "dataset_start_at": "2026-04-04T08:00:00Z",
                        "channels": [
                            {
                                "camera_slug": "demo-01",
                                "video_relpath": "videos/demo-01.mp4",
                                "result_relpath": "results/demo-01.jsonl",
                                "offset_ms": 0,
                            }
                        ],
                    }
                }
            )
            + "\n",
            encoding="utf-8",
        )
        (cache_root / "results" / "demo-01.jsonl").write_text("{}\n", encoding="utf-8")
        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)

        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "demo_fixed_camera"
        assert stream_session.active_result_version_id == cache_version.id
        assert stream_session.active_analysis_job_id is None
        assert session.scalars(select(AnalysisJob)).all() == []


def test_start_stream_session_skips_fixed_demo_cache_when_disk_package_is_missing(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-missing-package.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="missing-package-node", name="Missing Package Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, cache_version])
        session.flush()
        cache_stream_session = StreamSession(
            camera_id=camera.id,
            status="stopped",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="demo_fixed_camera",
            active_result_version_id=cache_version.id,
            active_analysis_job_id=None,
            stopped_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
        )
        session.add(cache_stream_session)
        session.flush()

        ingest_batch = ResultIngestBatch(
            analysis_result_version_id=cache_version.id,
            camera_id=camera.id,
            stream_session_id=cache_stream_session.id,
            dataset_slug="demo-cache-session-01",
            batch_sequence=1,
            payload_checksum="demo-cache-checksum",
            dataset_started_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(ingest_batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=cache_version.id,
                ingest_batch_id=ingest_batch.id,
                camera_id=camera.id,
                stream_session_id=cache_stream_session.id,
                dataset_slug="demo-cache-session-01",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        auto_job = session.get(AnalysisJob, stream_session.active_analysis_job_id)

        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert auto_job is not None
        assert auto_job.target_result_version_id != cache_version.id


def test_start_stream_session_skips_fixed_demo_cache_when_disk_package_is_invalid(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-invalid-package.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="invalid-package-node", name="Invalid Package Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, cache_version])
        session.flush()
        cache_stream_session = StreamSession(
            camera_id=camera.id,
            status="stopped",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="demo_fixed_camera",
            active_result_version_id=cache_version.id,
            active_analysis_job_id=None,
            stopped_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
        )
        session.add(cache_stream_session)
        session.flush()

        ingest_batch = ResultIngestBatch(
            analysis_result_version_id=cache_version.id,
            camera_id=camera.id,
            stream_session_id=cache_stream_session.id,
            dataset_slug="demo-cache-session-01",
            batch_sequence=1,
            payload_checksum="demo-cache-checksum",
            dataset_started_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(ingest_batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=cache_version.id,
                ingest_batch_id=ingest_batch.id,
                camera_id=camera.id,
                stream_session_id=cache_stream_session.id,
                dataset_slug="demo-cache-session-01",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        session.flush()

        cache_root = demo_cache.demo_cache_root_for_camera(camera_slug="demo-01")
        cache_root.mkdir(parents=True, exist_ok=True)
        (cache_root / "manifest.json").write_text(
            json.dumps(
                {
                    "manifest": {
                        "dataset_slug": "demo-01-cache",
                        "dataset_start_at": "2026-04-04T08:00:00Z",
                        "channels": [
                            {
                                "camera_slug": "demo-01",
                                "video_relpath": "../outside.mp4",
                                "result_relpath": "results/demo-01.jsonl",
                                "offset_ms": 0,
                            }
                        ],
                    }
                }
            ),
            encoding="utf-8",
        )
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        auto_job = session.get(AnalysisJob, stream_session.active_analysis_job_id)

        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert auto_job is not None
        assert auto_job.target_result_version_id != cache_version.id
```

Keep the existing non-demo stream-session tests in the same file as explicit regression controls, and include them in the pass/fail commands below so the slice proves unchanged bootstrap behavior outside the fixed demo cameras.

- [ ] **Step 2: Run the stream-session tests and verify they fail**

Run:

```bash
uv run pytest tests/system/test_stream_sessions.py -k "fixed_demo_cache_without_creating_auto_job or fixed_demo_cache_when_disk_package_is_missing or fixed_demo_cache_when_disk_package_is_invalid or empty_fixed_demo_cache or file_camera_session_starts_running or reuses_current_active_monitoring_result_before_creating_auto_job" -v
```

Expected: FAIL because bootstrap still treats database-only cache versions as hits.

- [ ] **Step 3: Tighten the bootstrap resolver**

```python
# apps/api/analysis/bootstrap.py
from apps.api.analysis.demo_cache import canonical_demo_cache_slug, validate_demo_cache_package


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
        .where(
            AnalysisResultVersion.slug == canonical_demo_cache_slug(camera.slug),
        )
        .order_by(AnalysisResultVersion.id.desc())
    )
    if candidate is None:
        return None
    if (
        validate_demo_cache_package(
            db,
            camera_id=camera.id,
            camera_slug=camera.slug,
            result_version_id=candidate.id,
        )
        is None
    ):
        return None
    return candidate
```

- [ ] **Step 4: Run the stream-session tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_stream_sessions.py -k "fixed_demo_cache_without_creating_auto_job or fixed_demo_cache_when_disk_package_is_missing or fixed_demo_cache_when_disk_package_is_invalid or empty_fixed_demo_cache or file_camera_session_starts_running or reuses_current_active_monitoring_result_before_creating_auto_job" -v
```

Expected: PASS

- [ ] **Step 5: Commit the bootstrap change**

```bash
git add apps/api/analysis/bootstrap.py tests/system/test_stream_sessions.py
git commit -m "fix: require disk-backed demo cache for bootstrap reuse"
```

## Task 3: Publish the Canonical Demo Cache After First Successful Auto-Startup

**Files:**
- Modify: `apps/api/analysis/demo_cache.py`
- Modify: `apps/api/analysis/worker.py`
- Modify: `tests/system/test_results_service.py`

- [ ] **Step 1: Add failing worker-success tests for demo cache publication**

First, lift the existing nested `seed_processing_job` helper out of
`test_auto_startup_worker_terminal_updates_session_and_publishes_refresh`
so these new tests can reuse it without copy-paste, then add:

```python
def test_auto_startup_success_materializes_canonical_demo_cache_without_downgrading_session(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

    monkeypatch.setattr(
        analysis_worker,
        "publish_realtime_dashboard_refreshes",
        lambda _camera_id: None,
        raising=False,
    )

    success_camera_id, success_session_id, success_lease = seed_processing_job(
        camera_slug="demo-01",
        session_suffix="1",
    )

    with SessionLocal() as session:
        job = session.get(AnalysisJob, success_lease.job_id)
        assert job is not None
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=success_camera_id,
                camera_slug="demo-01",
                stream_session_id=success_session_id,
                dataset_slug="realtime-demo-01-session-1",
                dataset_started_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
                result_version_slug=job.target_result_version.slug,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=77, bbox=[11, 21, 31, 41], score=0.93, class_id=0)],
                        track_points=[ResultTrackPointIngest(track_id=77, anchor_x=21.0, anchor_y=31.0)],
                        events=[],
                    )
                ],
            ),
        )
        session.commit()

    assert analysis_worker._mark_job_terminal(
        lease=success_lease,
        status="succeeded",
        activate_target_version=True,
    ) is True

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, success_session_id)
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "demo-01-demo-cache")
        )
        assert stream_session is not None
        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "auto_startup"
        assert canonical_version is not None
        assert canonical_version.id == stream_session.active_result_version_id

    assert (tmp_path / "runtime/demo/cache/demo-01/manifest.json").exists()


def test_auto_startup_success_keeps_session_ready_when_demo_cache_export_fails(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()
    monkeypatch.setattr(
        analysis_worker,
        "publish_realtime_dashboard_refreshes",
        lambda _camera_id: None,
        raising=False,
    )
    monkeypatch.setattr(
        analysis_worker,
        "_materialize_auto_startup_demo_cache",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("disk full")),
    )
    success_camera_id, success_session_id, success_lease = seed_processing_job(
        camera_slug="demo-01",
        session_suffix="2",
    )

    with SessionLocal() as session:
        job = session.get(AnalysisJob, success_lease.job_id)
        assert job is not None
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=success_camera_id,
                camera_slug="demo-01",
                stream_session_id=success_session_id,
                dataset_slug="realtime-demo-01-session-2",
                dataset_started_at=datetime(2026, 4, 4, 8, 5, tzinfo=UTC),
                result_version_slug=job.target_result_version.slug,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=88, bbox=[15, 25, 35, 45], score=0.94, class_id=0)],
                        track_points=[ResultTrackPointIngest(track_id=88, anchor_x=25.0, anchor_y=35.0)],
                        events=[],
                    )
                ],
            ),
        )
        session.commit()

    assert analysis_worker._mark_job_terminal(
        lease=success_lease,
        status="succeeded",
        activate_target_version=True,
    ) is True

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, success_session_id)
        assert stream_session is not None
        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.analysis_failure_reason is None
        assert session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "demo-01-demo-cache")
        ) is None
```

- [ ] **Step 2: Run the worker-success tests and verify they fail**

Run:

```bash
uv run pytest tests/system/test_results_service.py -k "auto_startup_worker_terminal_updates_session_and_publishes_refresh or auto_startup_success_materializes_canonical_demo_cache or demo_cache_export_fails" -v
```

Expected: FAIL because no post-success demo-cache publication path exists.

- [ ] **Step 3: Add post-success publication logic**

```python
# apps/api/analysis/demo_cache.py
from sqlalchemy import select


def publish_auto_startup_demo_cache(
    db: Session,
    *,
    job_id: int,
) -> bool:
    job = db.get(AnalysisJob, job_id)
    if job is None or job.job_type != "auto_startup" or job.status != "succeeded":
        return False
    camera = db.get(Camera, job.primary_camera_id)
    result_version = db.get(AnalysisResultVersion, job.target_result_version_id)
    if camera is None or result_version is None:
        return False
    if not is_demo_cache_eligible(camera_slug=camera.slug):
        return False

    canonical_slug = canonical_demo_cache_slug(camera.slug)
    existing = db.scalar(
        select(AnalysisResultVersion).where(AnalysisResultVersion.slug == canonical_slug)
    )
    if existing is not None and existing.id != result_version.id:
        return False

    materialize_demo_cache_package(
        db,
        camera_id=camera.id,
        result_version_id=result_version.id,
    )
    result_version.slug = canonical_slug
    result_version.display_name = f"{camera.name} Demo Cache"
    db.add(result_version)
    db.commit()
    return True
```

```python
# apps/api/analysis/worker.py
from apps.api.analysis.demo_cache import publish_auto_startup_demo_cache


def _materialize_auto_startup_demo_cache(*, job_id: int) -> bool:
    with SessionLocal() as db:
        return publish_auto_startup_demo_cache(db, job_id=job_id)


# inside _mark_job_terminal(), after the existing terminal_db.commit():
            terminal_db.commit()
            lease.current_token = _normalize_utc(finished_at)
            if refresh_camera_id is not None:
                try:
                    publish_realtime_dashboard_refreshes(refresh_camera_id)
                except Exception:  # pragma: no cover - defensive logging path
                    LOGGER.exception(
                        "Failed to publish realtime dashboard refresh for auto-startup job %s",
                        lease.job_id,
                    )

            if status == "succeeded" and job.job_type == "auto_startup":
                try:
                    _materialize_auto_startup_demo_cache(job_id=lease.job_id)
                except Exception:  # pragma: no cover - defensive logging path
                    LOGGER.exception(
                        "Failed to materialize demo cache after auto-startup success for job %s",
                        lease.job_id,
                    )
            return True
```

- [ ] **Step 4: Run the worker-success tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_results_service.py -k "auto_startup_worker_terminal_updates_session_and_publishes_refresh or auto_startup_success_materializes_canonical_demo_cache or demo_cache_export_fails" -v
```

Expected: PASS

- [ ] **Step 5: Commit the publication flow**

```bash
git add apps/api/analysis/demo_cache.py apps/api/analysis/worker.py tests/system/test_results_service.py
git commit -m "feat: publish demo cache after auto startup success"
```

## Task 4: Document the New Materialization Contract and Run Final Verification

**Files:**
- Modify: `README.md`
- Modify: `tests/system/test_runtime_files.py`

- [ ] **Step 1: Add the failing README contract test**

```python
def test_readme_mentions_demo_cache_materialization_for_fixed_demo_cameras() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")
    phase8_section = readme.split("## Phase 8 Automatic Realtime Analysis Bootstrap", maxsplit=1)[1]

    assert (
        "- The first successful `auto_startup` run for an eligible demo camera "
        "materializes `runtime/demo/cache/<camera-slug>/` and canonically promotes the "
        "result version to `<camera-slug>-demo-cache`."
    ) in phase8_section
    assert (
        "- Fixed demo-cache reuse only succeeds when the canonical "
        "`<camera-slug>-demo-cache` result still has database frame coverage and the "
        "matching disk package validates successfully."
    ) in phase8_section
    assert (
        "- If that disk package is missing or invalid, startup treats fixed demo cache as "
        "a miss and the UI does not claim fixed-cache readiness."
    ) in phase8_section
```

- [ ] **Step 2: Run the docs test and verify it fails**

Run:

```bash
uv run pytest tests/system/test_runtime_files.py -k "demo_cache_materialization_for_fixed_demo_cameras" -v
```

Expected: FAIL because README does not yet mention automatic cache materialization.

- [ ] **Step 3: Update the README contract**

```md
## Phase 8 Automatic Realtime Analysis Bootstrap

- The fixed demo-cache decision is controlled by `CITYMOT_DEMO_CACHE_ENABLED` and `CITYMOT_DEMO_CACHE_CAMERA_IDS`.
- `CITYMOT_DEMO_CACHE_CAMERA_IDS` is intentionally limited to the fixed demonstration set demo-01 through demo-14.
- When `CITYMOT_DEMO_CACHE_ENABLED=true` and the camera slug is listed in `CITYMOT_DEMO_CACHE_CAMERA_IDS`, startup first tries the fixed demo-cache slug `<camera-slug>-demo-cache`.
- Fixed demo-cache reuse only succeeds when the canonical `<camera-slug>-demo-cache` result still has database frame coverage and the matching disk package validates successfully.
- If fixed demo cache is not available, the platform next tries a reusable active realtime result for the same camera.
- If that disk package is missing or invalid, startup treats fixed demo cache as a miss and the UI does not claim fixed-cache readiness.
- If no reusable active realtime result exists, the backend creates an automatic `auto_startup` analysis job and the UI stays in an analyzing state until overlay coverage arrives.
- The first successful `auto_startup` run for an eligible demo camera materializes `runtime/demo/cache/<camera-slug>/` and canonically promotes the result version to `<camera-slug>-demo-cache`.
- If an `auto_startup` job for the same camera and active session is already queued or processing, the platform reuses that job instead of creating a duplicate.
- If the bootstrap path itself fails, `/devices` and `/realtime` truthfully show degraded analysis state while the session remains available for video-only monitoring.
- `/history` remains version-aware, but history defaults to the active monitoring result version while preserving manual alternate selection.
```

- [ ] **Step 4: Run the docs test and the final targeted verification**

Run:

```bash
uv run pytest tests/system/test_runtime_files.py -k "auto_realtime_bootstrap_and_history_defaulting or demo_cache_materialization_for_fixed_demo_cameras" -v
uv run pytest tests/system/test_analysis_demo_cache.py -v
uv run pytest tests/system/test_stream_sessions.py -k "fixed_demo_cache_without_creating_auto_job or fixed_demo_cache_when_disk_package_is_missing or fixed_demo_cache_when_disk_package_is_invalid or empty_fixed_demo_cache or file_camera_session_starts_running or reuses_current_active_monitoring_result_before_creating_auto_job" -v
uv run pytest tests/system/test_results_service.py -k "auto_startup_worker_terminal_updates_session_and_publishes_refresh or auto_startup_success_materializes_canonical_demo_cache or demo_cache_export_fails" -v
uv run pytest tests/system/test_realtime_api.py -k "overlay_status_distinctions" -v
uv run pytest tests/system/test_history_api.py -k "active_monitoring_result_version" -v
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/pages/RealtimePage.test.tsx src/pages/HistoryPage.test.tsx
```

Expected:

- all targeted pytest commands PASS
- targeted Vitest command PASS

- [ ] **Step 5: Commit the docs and contract freeze**

```bash
git add README.md tests/system/test_runtime_files.py
git commit -m "docs: describe demo cache materialization"
```

## Self-Review

- **Spec coverage:** The plan now locks and maps the spec's atomic publication rule, the full reuse-validation contract, invalid-package bootstrap misses, unchanged non-demo behavior, and the explicitly deferred manual rebuild / pruning follow-ups in addition to the core canonical-slug and disk-artifact publication flow.
- **Placeholder scan:** Removed the earlier dot-placeholders and malformed manifest examples, corrected the manifest snippets to the real top-level replay schema, and aligned the worker failure-path test with the actual post-success hook so every step now has concrete code and commands.
- **Type consistency:** The plan consistently uses `auto_startup`, `<camera-slug>-demo-cache`, `runtime/demo/cache/<camera-slug>/`, and the existing `AnalysisResultVersion` / `FrameResult` / `TrackObservation` / `TrackPoint` model names across tasks.
