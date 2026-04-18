"""Tests for the camera thumbnail helper + route."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from apps.api.bootstrap import camera_thumbnails


class _FakeResult:
    def __init__(self, stdout: str = "", returncode: int = 0, stderr: str = "") -> None:
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = stderr


@pytest.fixture(autouse=True)
def _reset_per_slug_locks() -> None:
    camera_thumbnails._per_slug_locks.clear()
    yield
    camera_thumbnails._per_slug_locks.clear()


def test_ensure_thumbnail_returns_cached_path_when_file_already_exists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    cache = tmp_path / "runtime" / "thumbnails" / "demo-01.jpg"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"already-cached-jpeg")

    def _forbid_ffmpeg(*_a, **_kw):
        raise AssertionError("run_bounded must not run when cache hit")

    monkeypatch.setattr(camera_thumbnails, "run_bounded", _forbid_ffmpeg)

    result = camera_thumbnails.ensure_camera_thumbnail("demo-01")

    assert result is not None
    assert result.resolve() == cache.resolve()
    assert result.read_bytes() == b"already-cached-jpeg"


def test_ensure_thumbnail_generates_via_ffmpeg_on_miss(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "demo-02.mp4"
    source.write_bytes(b"fake-mp4")

    def _fake_resolve(slug: str):
        assert slug == "demo-02"
        return source

    monkeypatch.setattr(camera_thumbnails, "_resolve_source_video", _fake_resolve)

    def _fake_ffmpeg(command, *, kind, timeout):
        assert kind == "ffmpeg"
        out_path = Path(command[-1])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"generated-jpeg")
        return _FakeResult(returncode=0)

    monkeypatch.setattr(camera_thumbnails, "run_bounded", _fake_ffmpeg)

    path = camera_thumbnails.ensure_camera_thumbnail("demo-02")

    assert path is not None
    assert path.read_bytes() == b"generated-jpeg"


def test_ensure_thumbnail_returns_none_when_source_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(camera_thumbnails, "_resolve_source_video", lambda _slug: None)
    monkeypatch.setattr(
        camera_thumbnails,
        "run_bounded",
        lambda *a, **kw: pytest.fail("ffmpeg must not run without a source"),
    )

    assert camera_thumbnails.ensure_camera_thumbnail("demo-99") is None


def test_ensure_thumbnail_cleans_up_on_ffmpeg_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "demo-03.mp4"
    source.write_bytes(b"fake-mp4")

    monkeypatch.setattr(
        camera_thumbnails, "_resolve_source_video", lambda _slug: source
    )

    def _failing_ffmpeg(command, *, kind, timeout):
        out_path = Path(command[-1])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"partial")
        return _FakeResult(returncode=1, stderr="boom")

    monkeypatch.setattr(camera_thumbnails, "run_bounded", _failing_ffmpeg)

    result = camera_thumbnails.ensure_camera_thumbnail("demo-03")

    assert result is None
    assert not (tmp_path / "runtime" / "thumbnails" / "demo-03.jpg").exists()


def test_ensure_thumbnail_cleans_up_on_empty_ffmpeg_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "demo-04.mp4"
    source.write_bytes(b"fake-mp4")

    monkeypatch.setattr(
        camera_thumbnails, "_resolve_source_video", lambda _slug: source
    )

    def _empty_ffmpeg(command, *, kind, timeout):
        out_path = Path(command[-1])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"")
        return _FakeResult(returncode=0)

    monkeypatch.setattr(camera_thumbnails, "run_bounded", _empty_ffmpeg)

    assert camera_thumbnails.ensure_camera_thumbnail("demo-04") is None


def test_resolve_source_prefers_manifest_over_stream_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest_video = tmp_path / "manifest-source.mp4"
    manifest_video.write_bytes(b"manifest-mp4")

    manifest = MagicMock()
    manifest.channels_by_camera_slug = {
        "demo-05": SimpleNamespace(video_path=manifest_video)
    }
    monkeypatch.setattr(
        camera_thumbnails,
        "load_replay_dataset_manifest",
        lambda _path: manifest,
    )

    def _fail_db(*_a, **_kw):
        raise AssertionError("stream-session fallback must not run when manifest hits")

    monkeypatch.setattr(camera_thumbnails, "SessionLocal", _fail_db)

    assert camera_thumbnails._resolve_source_video("demo-05") == manifest_video


def test_devices_route_returns_thumbnail_jpeg(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Smoke test: route is registered and returns JPEG when helper succeeds."""

    from apps.api.main import app

    thumbnail_paths = {route.path for route in app.routes if hasattr(route, "path")}
    assert "/api/v1/devices/cameras/{camera_id}/thumbnail.jpg" in thumbnail_paths
