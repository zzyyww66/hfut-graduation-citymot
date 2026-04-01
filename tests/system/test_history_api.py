from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.models import HistoryExportAsset, HistoryExportJob
from apps.api.settings import get_settings


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def build_alembic_config() -> Config:
    return Config("alembic.ini")


def test_history_export_models_are_registered() -> None:
    assert HistoryExportJob.__tablename__ == "history_export_jobs"
    assert HistoryExportAsset.__tablename__ == "history_export_assets"
    assert HistoryExportAsset.__table__.c.export_job_id.unique is True


def test_phase_seven_migration_creates_history_export_constraints_and_indexes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase7_history.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        job_check_constraints = {
            constraint["name"]
            for constraint in inspector.get_check_constraints("history_export_jobs")
            if constraint["name"] is not None
        }
        job_indexes = {
            tuple(index["column_names"])
            for index in inspector.get_indexes("history_export_jobs")
        }
        asset_indexes = {
            tuple(index["column_names"]): bool(index["unique"])
            for index in inspector.get_indexes("history_export_assets")
        }
    finally:
        engine.dispose()

    assert "ck_history_export_jobs_history_export_kind" in job_check_constraints
    assert "ck_history_export_jobs_history_export_status" in job_check_constraints
    assert ("requested_by_user_id",) in job_indexes
    assert ("export_kind",) in job_indexes
    assert ("primary_camera_id",) in job_indexes
    assert ("anchor_at",) in job_indexes
    assert ("result_version_id",) in job_indexes
    assert ("status",) in job_indexes
    assert ("export_job_id",) in asset_indexes
    assert asset_indexes[("export_job_id",)] is True
