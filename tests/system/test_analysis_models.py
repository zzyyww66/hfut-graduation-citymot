from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.db.models import AnalysisJob, AnalysisJobRun
from apps.api.settings import Settings, get_settings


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
