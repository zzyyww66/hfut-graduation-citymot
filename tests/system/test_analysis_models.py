from pathlib import Path
from typing import Literal, get_args, get_origin

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, text

from apps.api.analysis import ANALYSIS_JOB_TYPES
from apps.api.analysis.schemas import AnalysisJobRead
from apps.api.db.base import Base
from apps.api.db.models import AnalysisJob, AnalysisJobRun, StreamSession
from apps.api.devices.schemas import StreamSessionRead
from apps.api.realtime.schemas import RealtimeChannelSummaryRead
from apps.api.settings import Settings, get_settings

EXPECTED_ANALYSIS_STATES = (
    "ready_with_overlay",
    "starting_analysis",
    "video_only_degraded",
    "stopped",
)


def test_phase_eight_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CITYMOT_ANALYSIS_JOBS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_ANALYSIS_JOB_PROCESSING_STALE_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_ANALYSIS_JOB_LEASE_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_ANALYSIS_JOB_MAX_ATTEMPTS", raising=False)
    monkeypatch.delenv("CITYMOT_ANALYSIS_JOB_MAX_RECENT", raising=False)
    monkeypatch.delenv("CITYMOT_ANALYSIS_TRACK_DETAIL_FRAME_LIMIT", raising=False)

    settings = Settings(_env_file=None)

    assert settings.analysis_jobs_root == Path("runtime/history/analysis-jobs")
    assert settings.analysis_job_processing_stale_seconds == 120
    assert settings.analysis_job_lease_seconds == 30
    assert settings.analysis_job_max_attempts == 3
    assert settings.analysis_job_max_recent == 5
    assert settings.analysis_track_detail_frame_limit == 3


def test_phase_eight_analysis_tables_are_registered() -> None:
    assert AnalysisJob
    assert AnalysisJobRun
    assert {"analysis_jobs", "analysis_job_runs"} <= set(Base.metadata.tables)
    assert "target_result_version_id" in AnalysisJob.__table__.c
    assert "requested_camera_ids" in AnalysisJob.__table__.c
    assert "failure_stage" in AnalysisJob.__table__.c
    assert "failure_stage" in AnalysisJobRun.__table__.c


def test_auto_startup_analysis_contract_is_registered() -> None:
    validated_job = AnalysisJobRead.model_validate(
        {
            "id": 1,
            "job_type": "auto_startup",
            "status": "queued",
            "primary_camera_id": 3,
            "camera_ids": [3],
            "anchor_at": "2026-04-03T00:00:00Z",
            "window_start": "2026-04-02T23:59:00Z",
            "window_end": "2026-04-03T00:01:00Z",
            "progress_percent": 0,
            "failure_reason": None,
            "failure_stage": None,
            "requested_note": None,
            "base_result_version_id": None,
            "target_result_version": {
                "id": 10,
                "slug": "auto-startup-20260403",
                "source_type": "offline_reanalysis",
                "display_name": "Auto Startup 20260403",
            },
            "created_at": "2026-04-03T00:00:00Z",
            "started_at": None,
            "finished_at": None,
            "runs": [],
        }
    )

    assert ANALYSIS_JOB_TYPES == ("offline_reanalysis", "auto_startup")
    assert AnalysisJob.__table__.c.job_type.type.enums == list(ANALYSIS_JOB_TYPES)
    assert AnalysisJob.__table__.c.requested_by_user_id.nullable is True
    assert next(iter(AnalysisJob.__table__.c.requested_by_user_id.foreign_keys)).ondelete == "SET NULL"
    assert get_origin(AnalysisJobRead.model_fields["job_type"].annotation) is Literal
    assert get_args(AnalysisJobRead.model_fields["job_type"].annotation) == ANALYSIS_JOB_TYPES
    assert validated_job.job_type == "auto_startup"
    assert StreamSession.__table__.c.analysis_state.nullable is False
    assert StreamSession.__table__.c.analysis_state.default is not None
    assert StreamSession.__table__.c.analysis_state.default.arg == "stopped"
    assert StreamSession.__table__.c.analysis_state.server_default is not None
    assert str(StreamSession.__table__.c.analysis_state.server_default.arg) == "stopped"
    assert {
        "analysis_state",
        "analysis_origin",
        "active_result_version_id",
        "active_analysis_job_id",
        "analysis_failure_stage",
        "analysis_failure_reason",
    } <= set(StreamSession.__table__.c.keys())
    assert {
        "analysis_state",
        "analysis_origin",
        "active_result_version_id",
        "active_analysis_job_id",
        "analysis_failure_stage",
        "analysis_failure_reason",
    } <= set(StreamSessionRead.model_fields)
    assert {
        "analysis_state",
        "analysis_origin",
        "active_result_version_id",
        "active_analysis_job_id",
        "analysis_failure_stage",
        "analysis_failure_reason",
    } <= set(RealtimeChannelSummaryRead.model_fields)
    stream_session_analysis_state = StreamSessionRead.model_fields["analysis_state"].annotation
    realtime_analysis_state = RealtimeChannelSummaryRead.model_fields["analysis_state"].annotation
    assert get_origin(stream_session_analysis_state) is Literal
    assert get_args(stream_session_analysis_state) == EXPECTED_ANALYSIS_STATES
    assert get_origin(realtime_analysis_state) is Literal
    assert get_args(realtime_analysis_state) == EXPECTED_ANALYSIS_STATES


def test_auto_realtime_analysis_settings_default_to_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CITYMOT_DEMO_CACHE_ENABLED", raising=False)
    monkeypatch.delenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", raising=False)

    settings = Settings(_env_file=None)

    assert settings.demo_cache_enabled is False
    assert settings.demo_cache_camera_ids == []


def test_auto_realtime_analysis_settings_reject_non_fixed_demo_camera_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CITYMOT_DEMO_CACHE_CAMERA_IDS",
        '["demo-01", "demo-15", "lab-cam-01"]',
    )

    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    error_text = str(exc_info.value)
    assert "demo-15" in error_text
    assert "lab-cam-01" in error_text
    assert "demo-01 through demo-14" in error_text


def test_phase_eight_migration_creates_analysis_tables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase8_analysis.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    get_settings.cache_clear()

    command.upgrade(Config("alembic.ini"), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert "analysis_jobs" in inspector.get_table_names()
        assert "analysis_job_runs" in inspector.get_table_names()
        job_columns = {column["name"] for column in inspector.get_columns("analysis_jobs")}
        assert {
            "requested_by_user_id",
            "requested_camera_ids",
            "target_result_version_id",
            "progress_percent",
            "failure_stage",
        } <= job_columns
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_phase_eight_auto_realtime_migration_adds_stream_session_analysis_columns(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase8_auto_realtime.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    get_settings.cache_clear()

    alembic_config = Config("alembic.ini")
    command.upgrade(alembic_config, "20260402_0012")

    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO cameras (slug, name, source_type, source_uri)
                    VALUES (:slug, :name, :source_type, :source_uri)
                    """
                ),
                {
                    "slug": "camera-01",
                    "name": "Camera 01",
                    "source_type": "rtsp",
                    "source_uri": "rtsp://camera-01",
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO stream_sessions (
                        camera_id,
                        status,
                        health_state,
                        reconnect_backoff_seconds,
                        normalized_source
                    )
                    VALUES (
                        :camera_id,
                        :status,
                        :health_state,
                        :reconnect_backoff_seconds,
                        :normalized_source
                    )
                    """
                ),
                {
                    "camera_id": 1,
                    "status": "running",
                    "health_state": "healthy",
                    "reconnect_backoff_seconds": 5,
                    "normalized_source": '{"uri": "rtsp://camera-01"}',
                },
            )

        command.upgrade(alembic_config, "head")

        inspector = inspect(engine)
        analysis_job_columns = {
            column["name"]: column for column in inspector.get_columns("analysis_jobs")
        }
        stream_session_columns = {
            column["name"]: column for column in inspector.get_columns("stream_sessions")
        }
        requested_by_user_fk = next(
            foreign_key
            for foreign_key in inspector.get_foreign_keys("analysis_jobs")
            if foreign_key["constrained_columns"] == ["requested_by_user_id"]
        )

        assert analysis_job_columns["requested_by_user_id"]["nullable"] is True
        assert requested_by_user_fk["options"].get("ondelete") == "SET NULL"
        assert {
            "analysis_state",
            "analysis_origin",
            "active_result_version_id",
            "active_analysis_job_id",
            "analysis_failure_stage",
            "analysis_failure_reason",
        } <= set(stream_session_columns)
        assert stream_session_columns["analysis_state"]["nullable"] is False
        assert "stopped" in str(stream_session_columns["analysis_state"]["default"]).lower()
        assert any(
            "auto_startup" in (constraint.get("sqltext") or "")
            for constraint in inspector.get_check_constraints("analysis_jobs")
        )
        with engine.connect() as connection:
            analysis_states = connection.execute(text("SELECT analysis_state FROM stream_sessions")).scalars().all()
        assert analysis_states == ["stopped"]
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_phase_eight_auto_realtime_migration_rejects_unsafe_downgrade(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase8_auto_realtime_downgrade.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    get_settings.cache_clear()

    alembic_config = Config("alembic.ini")
    command.upgrade(alembic_config, "head")

    with pytest.raises(RuntimeError, match="irreversible"):
        command.downgrade(alembic_config, "20260402_0012")

    get_settings.cache_clear()
