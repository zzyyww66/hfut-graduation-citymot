"""Tests for camera frame dimension preload + cache (A7)."""

from __future__ import annotations

import inspect
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from apps.api.bootstrap import camera_resolutions
from apps.api.db.models import Camera


class _FakeResult:
    def __init__(self, stdout: str = "", returncode: int = 0, stderr: str = "") -> None:
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = stderr


def test_camera_model_exposes_frame_size_columns() -> None:
    columns = {column.name for column in Camera.__table__.columns}
    assert {"frame_width", "frame_height"}.issubset(columns)


def test_results_service_reads_persisted_dimensions_before_ffprobe(monkeypatch: pytest.MonkeyPatch) -> None:
    """When cameras.frame_width/height are populated, no subprocess should fire."""

    from apps.api.results import service as results_service

    results_service._VIDEO_RESOLUTION_CACHE.pop(42, None)

    fake_session = MagicMock()
    fake_session.__enter__.return_value = fake_session
    fake_session.__exit__.return_value = False
    row = MagicMock()
    row.slug = "demo-01"
    row.frame_width = 1920
    row.frame_height = 1080
    execute_result = MagicMock()
    execute_result.one_or_none.return_value = row
    fake_session.execute.return_value = execute_result

    monkeypatch.setattr(results_service, "SessionLocal", lambda: fake_session)

    def _fail_run_bounded(*args, **kwargs):
        raise AssertionError("ffprobe must not run when dimensions are persisted")

    monkeypatch.setattr(
        "apps.api.platform.subprocess.run_bounded",
        _fail_run_bounded,
    )

    width, height = results_service._probe_video_resolution_for_camera(42)

    assert (width, height) == (1920, 1080)
    assert results_service._VIDEO_RESOLUTION_CACHE[42] == (1920, 1080)

    results_service._VIDEO_RESOLUTION_CACHE.pop(42, None)


def test_preload_is_noop_when_manifest_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_fnf(_path):
        raise FileNotFoundError("no manifest in test env")

    monkeypatch.setattr(camera_resolutions, "load_replay_dataset_manifest", _raise_fnf)

    assert camera_resolutions.preload_camera_frame_dimensions() == 0


def test_preload_skips_cameras_with_persisted_dimensions(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_session = MagicMock()
    fake_session.__enter__.return_value = fake_session
    fake_session.__exit__.return_value = False

    persisted_row = MagicMock()
    persisted_row.id = 1
    persisted_row.slug = "demo-01"
    persisted_row.frame_width = 1280
    persisted_row.frame_height = 720

    execute_result = MagicMock()
    execute_result.all.return_value = [persisted_row]
    fake_session.execute.return_value = execute_result

    manifest = MagicMock()
    manifest.channels_by_camera_slug = {}

    monkeypatch.setattr(camera_resolutions, "SessionLocal", lambda: fake_session)
    monkeypatch.setattr(camera_resolutions, "load_replay_dataset_manifest", lambda _path: manifest)

    def _fail_run_bounded(*args, **kwargs):
        raise AssertionError("ffprobe must not run when dimensions are persisted")

    monkeypatch.setattr(camera_resolutions, "run_bounded", _fail_run_bounded)

    updates = camera_resolutions.preload_camera_frame_dimensions()

    assert updates == 0


def test_preload_probes_and_writes_back_when_null(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_session = MagicMock()
    fake_session.__enter__.return_value = fake_session
    fake_session.__exit__.return_value = False

    null_row = MagicMock()
    null_row.id = 7
    null_row.slug = "demo-02"
    null_row.frame_width = None
    null_row.frame_height = None

    execute_result = MagicMock()
    execute_result.all.return_value = [null_row]
    fake_session.execute.return_value = execute_result

    video_path = tmp_path / "demo-02.mp4"
    video_path.write_bytes(b"")
    channel = MagicMock()
    channel.video_path = video_path
    manifest = MagicMock()
    manifest.channels_by_camera_slug = {"demo-02": channel}

    monkeypatch.setattr(camera_resolutions, "SessionLocal", lambda: fake_session)
    monkeypatch.setattr(camera_resolutions, "load_replay_dataset_manifest", lambda _path: manifest)

    def _run_bounded_ok(command, *, kind, timeout):
        assert kind == "ffprobe"
        assert "ffprobe" in command[0]
        return _FakeResult(stdout="1280,720\n", returncode=0)

    monkeypatch.setattr(camera_resolutions, "run_bounded", _run_bounded_ok)

    updates = camera_resolutions.preload_camera_frame_dimensions()

    assert updates == 1
    fake_session.commit.assert_called_once()
    # The execute calls should include at least: 1x select, 1x update.
    assert fake_session.execute.call_count >= 2


def test_preload_logs_and_skips_when_ffprobe_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_session = MagicMock()
    fake_session.__enter__.return_value = fake_session
    fake_session.__exit__.return_value = False

    null_row = MagicMock()
    null_row.id = 9
    null_row.slug = "demo-03"
    null_row.frame_width = None
    null_row.frame_height = None

    execute_result = MagicMock()
    execute_result.all.return_value = [null_row]
    fake_session.execute.return_value = execute_result

    video_path = tmp_path / "demo-03.mp4"
    video_path.write_bytes(b"")
    channel = MagicMock()
    channel.video_path = video_path
    manifest = MagicMock()
    manifest.channels_by_camera_slug = {"demo-03": channel}

    monkeypatch.setattr(camera_resolutions, "SessionLocal", lambda: fake_session)
    monkeypatch.setattr(camera_resolutions, "load_replay_dataset_manifest", lambda _path: manifest)

    monkeypatch.setattr(
        camera_resolutions,
        "run_bounded",
        lambda command, *, kind, timeout: _FakeResult(returncode=1, stderr="boom"),
    )

    updates = camera_resolutions.preload_camera_frame_dimensions()

    assert updates == 0
    fake_session.commit.assert_not_called()


def test_main_lifespan_launches_camera_preload(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression guard: startup daemon must call preload_camera_frame_dimensions."""

    from apps.api import main as app_main

    source = inspect.getsource(app_main._launch_hls_preheat)
    assert "preload_camera_frame_dimensions" in source
    assert "preheat_demo_primary_hls" in source
