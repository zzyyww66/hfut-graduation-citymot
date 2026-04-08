import json
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint, create_engine, inspect, select
from sqlalchemy.orm import Session

from apps.api.db.base import Base
from apps.api.db.models import (
    AnalysisResultVersion,
    FrameResult,
    ResultIngestBatch,
    TrackObservation,
    TrackPoint,
)
from apps.api.results.package import (
    ReplayDatasetManifestError,
    load_replay_dataset_manifest,
    resolve_result_frame_timestamp_ms,
)
from apps.api.settings import Settings, get_settings


def clear_phase_five_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CITYMOT_RESULTS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_MANIFEST_PATH", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_EDGE_INGEST_API_BASE_URL", raising=False)
    monkeypatch.delenv("CITYMOT_EDGE_INGEST_TOKEN", raising=False)


def test_phase_five_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_phase_five_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.results_root == Path("runtime/demo/results")
    assert settings.result_manifest_path == Path("runtime/demo/results/manifest.json")
    assert settings.result_replay_batch_size == 12
    assert settings.result_replay_tick_seconds == 0.25
    assert settings.edge_ingest_api_base_url == "http://127.0.0.1:8000/api/v1"
    assert settings.edge_ingest_token.get_secret_value() == "dev-phase5-edge-token"


def test_replay_manifest_loader_preserves_channel_mapping_without_forcing_fps(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "city-demo"
    dataset_dir.mkdir()
    manifest_path = dataset_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "phase8-demo14-boxmot-baseline",
                "dataset_start_at": "2026-03-30T08:00:00Z",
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

    manifest = load_replay_dataset_manifest(manifest_path)

    assert manifest.dataset_slug == "phase8-demo14-boxmot-baseline"
    assert manifest.channels_by_camera_slug["demo-01"].result_path == dataset_dir / "results/demo-01.jsonl"
    assert manifest.channels_by_camera_slug["demo-01"].fps is None


def test_manifest_timestamp_helper_falls_back_to_frame_index_and_fps(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "city-demo"
    dataset_dir.mkdir()
    manifest_path = dataset_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "phase8-demo14-boxmot-baseline",
                "dataset_start_at": "2026-03-30T08:00:00Z",
                "channels": [
                    {
                        "camera_slug": "demo-01",
                        "video_relpath": "videos/demo-01.mp4",
                        "result_relpath": "results/demo-01.jsonl",
                        "offset_ms": 0,
                        "fps": 25.0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    manifest = load_replay_dataset_manifest(manifest_path)
    channel = manifest.channels_by_camera_slug["demo-01"]

    assert resolve_result_frame_timestamp_ms({"frame_index": 10}, channel) == 400


def test_replay_manifest_loader_rejects_missing_required_fields(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "phase8-demo14-boxmot-baseline",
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

    with pytest.raises(ReplayDatasetManifestError, match="dataset_start_at"):
        load_replay_dataset_manifest(manifest_path)


def test_replay_manifest_loader_rejects_paths_that_escape_dataset_root(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "city-demo"
    dataset_dir.mkdir()
    manifest_path = dataset_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "phase8-demo14-boxmot-baseline",
                "dataset_start_at": "2026-03-30T08:00:00Z",
                "channels": [
                    {
                        "camera_slug": "demo-01",
                        "video_relpath": "../outside/demo-01.mp4",
                        "result_relpath": "results/demo-01.jsonl",
                        "offset_ms": 0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ReplayDatasetManifestError, match="video_relpath"):
        load_replay_dataset_manifest(manifest_path)


def test_phase_five_tables_are_registered() -> None:
    assert AnalysisResultVersion
    assert ResultIngestBatch
    assert FrameResult
    assert TrackObservation
    assert TrackPoint
    assert {
        "analysis_result_versions",
        "result_ingest_batches",
        "frame_results",
        "track_observations",
        "track_points",
    } <= set(Base.metadata.tables)
    unique_constraints = {
        tuple(column.name for column in constraint.columns)
        for constraint in TrackObservation.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("frame_result_id", "track_id") in unique_constraints
    assert "conflict_count" in ResultIngestBatch.__table__.c
    assert "failed_delivery_count" in ResultIngestBatch.__table__.c
    assert "last_error_detail" in ResultIngestBatch.__table__.c
    batch_unique_constraints = {
        tuple(column.name for column in constraint.columns)
        for constraint in ResultIngestBatch.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("id", "analysis_result_version_id", "camera_id", "stream_session_id") in batch_unique_constraints
    frame_foreign_keys = {
        (
            tuple(column.name for column in constraint.columns),
            tuple(element.column.name for element in constraint.elements),
            tuple(element.column.table.name for element in constraint.elements),
        )
        for constraint in FrameResult.__table__.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    }
    assert (
        ("ingest_batch_id", "analysis_result_version_id", "camera_id", "stream_session_id"),
        ("id", "analysis_result_version_id", "camera_id", "stream_session_id"),
        ("result_ingest_batches", "result_ingest_batches", "result_ingest_batches", "result_ingest_batches"),
    ) in frame_foreign_keys


def test_phase_five_migration_creates_result_tables(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase5_results.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    get_settings.cache_clear()

    command.upgrade(Config("alembic.ini"), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert "analysis_result_versions" in inspector.get_table_names()
        assert "result_ingest_batches" in inspector.get_table_names()
        assert "frame_results" in inspector.get_table_names()
        assert "track_observations" in inspector.get_table_names()
        assert "track_points" in inspector.get_table_names()
        track_observation_constraints = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("track_observations")
        }
        assert ("frame_result_id", "track_id") in track_observation_constraints
        batch_unique_constraints = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("result_ingest_batches")
        }
        assert ("id", "analysis_result_version_id", "camera_id", "stream_session_id") in batch_unique_constraints
        batch_columns = {column["name"] for column in inspector.get_columns("result_ingest_batches")}
        assert {"conflict_count", "failed_delivery_count", "last_error_detail"} <= batch_columns
        frame_foreign_keys = {
            (
                tuple(foreign_key["constrained_columns"]),
                tuple(foreign_key["referred_columns"]),
                foreign_key["referred_table"],
            )
            for foreign_key in inspector.get_foreign_keys("frame_results")
        }
        assert (
            ("ingest_batch_id", "analysis_result_version_id", "camera_id", "stream_session_id"),
            ("id", "analysis_result_version_id", "camera_id", "stream_session_id"),
            "result_ingest_batches",
        ) in frame_foreign_keys

        with Session(engine) as session:
            versions = session.execute(
                select(
                    AnalysisResultVersion.slug,
                    AnalysisResultVersion.source_type,
                    AnalysisResultVersion.display_name,
                    AnalysisResultVersion.is_active,
                )
            ).all()
        assert versions == [("realtime", "realtime", "Realtime", True)]
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_phase_five_diagnostics_migration_upgrades_existing_phase_five_schema(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase5_results_upgrade.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    get_settings.cache_clear()

    alembic_config = Config("alembic.ini")
    command.upgrade(alembic_config, "20260330_0006")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        batch_columns = {column["name"] for column in inspector.get_columns("result_ingest_batches")}
        assert "conflict_count" not in batch_columns
        assert "failed_delivery_count" not in batch_columns
        assert "last_error_detail" not in batch_columns
    finally:
        engine.dispose()

    command.upgrade(alembic_config, "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        batch_columns = {column["name"] for column in inspector.get_columns("result_ingest_batches")}
        assert {"conflict_count", "failed_delivery_count", "last_error_detail"} <= batch_columns
    finally:
        engine.dispose()
        get_settings.cache_clear()
