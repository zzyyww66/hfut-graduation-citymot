import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from apps.api.analysis import demo_cache
from apps.api.db.models import (
    AnalysisResultVersion,
    Camera,
    EdgeNode,
    FrameResult,
    ResultIngestBatch,
    StreamSession,
    TrackObservation,
    TrackPoint,
)
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.results.schemas import ResultFrameIngest
from apps.api.settings import get_settings


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def restore_session_local_bind() -> None:
    original_bind = SessionLocal.kw.get("bind")
    yield
    SessionLocal.configure(bind=original_bind)


@pytest.fixture
def configured_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'analysis_demo_cache.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    return database_url


def test_demo_cache_root_and_slug_are_deterministic(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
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


def test_materialize_demo_cache_package_writes_manifest_and_jsonl(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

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
    result_record = ResultFrameIngest.model_validate_json(result_text.strip())
    assert '"camera_slug":"demo-01"' in manifest_text
    assert '"result_relpath":"results/demo-01.jsonl"' in manifest_text
    assert '"track_id":44' in result_text
    assert result_record.tracks[0].track_id == 44
    assert result_record.track_points[0].track_id == 44
    assert result_record.track_points[0].anchor_x == 20.0
    assert result_record.track_points[0].anchor_y == 30.0


def test_validate_demo_cache_package_rejects_missing_broken_or_uncovered_package(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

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
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "demo-01.mp4"},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([edge_node, camera, result_version, stream_session])
        session.flush()
        batch = ResultIngestBatch(
            analysis_result_version_id=result_version.id,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            dataset_slug="demo-01-demo-cache",
            batch_sequence=1,
            payload_checksum="broken-demo-cache",
            dataset_started_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=result_version.id,
                ingest_batch_id=batch.id,
                camera_id=camera.id,
                stream_session_id=stream_session.id,
                dataset_slug="demo-01-demo-cache",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        session.commit()

        camera_id = camera.id
        result_version_id = result_version.id

    broken_root = tmp_path / "runtime/demo/cache/demo-01"
    broken_root.mkdir(parents=True, exist_ok=True)
    (broken_root / "manifest.json").write_text(
        json.dumps(
            {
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
        ),
        encoding="utf-8",
    )

    with SessionLocal() as session:
        assert (
            demo_cache.validate_demo_cache_package(
                session,
                camera_id=camera_id,
                camera_slug="demo-01",
                result_version_id=result_version_id,
            )
            is None
        )


def test_validate_demo_cache_package_uses_canonical_result_version_when_result_version_id_omitted(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

    package_root = tmp_path / "runtime/demo/cache/demo-01"
    results_root = package_root / "results"
    results_root.mkdir(parents=True, exist_ok=True)
    (package_root / "manifest.json").write_text(
        json.dumps(
            {
                "dataset_slug": "demo-01-demo-cache",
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
        ),
        encoding="utf-8",
    )
    (results_root / "demo-01.jsonl").write_text(
        json.dumps({"frame_index": 1, "frame_timestamp_ms": 0, "detections": [], "tracks": [], "events": []}) + "\n",
        encoding="utf-8",
    )

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="canonical-node", name="Canonical Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="demo-01.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "demo-01.mp4"},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()

        camera_id = camera.id
        stream_session_id = stream_session.id

    with SessionLocal() as session:
        assert (
            demo_cache.validate_demo_cache_package(
                session,
                camera_id=camera_id,
                camera_slug="demo-01",
            )
            is None
        )

        canonical_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add(canonical_version)
        session.commit()

        assert (
            demo_cache.validate_demo_cache_package(
                session,
                camera_id=camera_id,
                camera_slug="demo-01",
            )
            is None
        )

        batch = ResultIngestBatch(
            analysis_result_version_id=canonical_version.id,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            dataset_slug="demo-01-demo-cache",
            batch_sequence=1,
            payload_checksum="canonical-demo-cache",
            dataset_started_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=canonical_version.id,
                ingest_batch_id=batch.id,
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                dataset_slug="demo-01-demo-cache",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        session.commit()

        package = demo_cache.validate_demo_cache_package(
            session,
            camera_id=camera_id,
            camera_slug="demo-01",
        )

    assert package is not None
    assert package.package_root == package_root
    assert package.result_path == results_root / "demo-01.jsonl"


def test_validate_demo_cache_package_rejects_stale_explicit_version_manifest_metadata(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="stale-node", name="Stale Node", node_type="single_machine")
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
        stream_session = StreamSession(
            camera=camera,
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
        session.add_all([edge_node, camera, result_version, stream_session])
        session.flush()
        batch = ResultIngestBatch(
            analysis_result_version_id=result_version.id,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            dataset_slug="realtime-demo-01-session-21",
            batch_sequence=1,
            payload_checksum="stale-demo-cache",
            dataset_started_at=datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(batch)
        session.flush()
        session.add(
            FrameResult(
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
        )
        session.commit()

        camera_id = camera.id
        result_version_id = result_version.id

    package_root = tmp_path / "runtime/demo/cache/demo-01"
    results_root = package_root / "results"
    results_root.mkdir(parents=True, exist_ok=True)
    (package_root / "manifest.json").write_text(
        json.dumps(
            {
                "dataset_slug": "demo-01-demo-cache",
                "dataset_start_at": "2026-04-04T08:00:00Z",
                "channels": [
                    {
                        "camera_slug": "demo-01",
                        "video_relpath": "videos/demo-01.mp4",
                        "result_relpath": "results/demo-01.jsonl",
                        "offset_ms": 0,
                    }
                ],
                "source_metadata": {
                    "analysis_origin": "auto_startup",
                    "materialized_from_result_version_slug": "different-result-version",
                },
            }
        ),
        encoding="utf-8",
    )
    (results_root / "demo-01.jsonl").write_text(
        json.dumps({"frame_index": 1, "frame_timestamp_ms": 0, "detections": [], "tracks": [], "track_points": [], "events": []})
        + "\n",
        encoding="utf-8",
    )

    with SessionLocal() as session:
        assert (
            demo_cache.validate_demo_cache_package(
                session,
                camera_id=camera_id,
                camera_slug="demo-01",
                result_version_id=result_version_id,
            )
            is None
        )
