from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from apps.api.results import dataset_health as dataset_health_module
from apps.api.db.session import SessionLocal
from apps.api.settings import get_settings
from tests.system.test_auth_api import (
    bearer_headers,
    build_client_with_seeded_canonical_roles,
    seed_canonical_role_user,
    seed_user,
)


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


def _write_source_video(
    path: Path,
    *,
    fps: float,
    frame_count: int,
    size: tuple[int, int] = (80, 48),
) -> None:
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        size,
    )
    assert writer.isOpened(), f"Failed to open video writer for {path}"
    for frame_index in range(frame_count):
        frame = np.full((size[1], size[0], 3), 24 + frame_index, dtype=np.uint8)
        writer.write(frame)
    writer.release()


def _write_manifest(
    dataset_root: Path,
    *,
    channels: list[dict[str, object]],
    dataset_slug: str = "phase8-demo14-boxmot-baseline",
) -> Path:
    manifest_path = dataset_root / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": dataset_slug,
                "dataset_start_at": "2026-03-31T02:00:00Z",
                "channels": channels,
            }
        ),
        encoding="utf-8",
    )
    return manifest_path


def _build_operator_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[TestClient, dict[str, str]]:
    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)
    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="monitoring_operator",
            email="operator@citymot.io",
            password="operator-pass",
            display_name="Monitoring Operator",
        )

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "operator@citymot.io", "password": "operator-pass"},
    )
    assert login_response.status_code == 200
    return client, bearer_headers(str(login_response.json()["access_token"]))


def test_runtime_demo_dataset_endpoint_returns_manifest_level_health_for_monitoring_operator(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset_root = tmp_path / "runtime" / "demo" / "results"
    video_path = dataset_root / "videos" / "demo-01.mp4"
    result_path = dataset_root / "results" / "demo-01.jsonl"
    video_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    _write_source_video(video_path, fps=6.0, frame_count=12)
    result_path.write_text('{"frame_index":0}\n', encoding="utf-8")

    manifest_path = _write_manifest(
        dataset_root,
        channels=[
            {
                "camera_slug": "demo-01",
                "video_relpath": "videos/demo-01.mp4",
                "result_relpath": "results/demo-01.jsonl",
                "offset_ms": 0,
                "fps": 6.0,
            },
            {
                "camera_slug": "demo-02",
                "video_relpath": "videos/demo-02.mp4",
                "result_relpath": "results/demo-02.jsonl",
                "offset_ms": 250,
                "fps": 12.0,
            },
        ],
    )
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setattr(
        dataset_health_module,
        "probe_replay_video_codec_metadata",
        lambda _video_path: {
            "codec_name": "mpeg4",
            "profile": "Simple",
        },
        raising=False,
    )

    client, headers = _build_operator_client(monkeypatch, tmp_path)

    response = client.get("/api/v1/system/runtime/demo-dataset", headers=headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload["dataset_slug"] == "phase8-demo14-boxmot-baseline"
    assert payload["manifest_path"] == str(manifest_path)
    assert payload["channel_count"] == 2
    assert payload["channels_by_camera_slug"]["demo-01"] == {
        "camera_slug": "demo-01",
        "video_path": str(video_path),
        "result_path": str(result_path),
        "result_source_kind": "replay_dataset",
        "result_jsonl_exists": True,
        "result_jsonl_parse_status": "ok",
        "result_jsonl_parse_error": None,
        "video_probe": {
            "codec_name": "mpeg4",
            "profile": "Simple",
            "fps": 6.0,
            "frame_count": 12,
            "duration_seconds": 2.0,
            "width": 80,
            "height": 48,
        },
    }
    assert payload["channels_by_camera_slug"]["demo-02"]["result_jsonl_exists"] is False
    assert payload["channels_by_camera_slug"]["demo-02"]["result_jsonl_parse_status"] == "missing"
    assert payload["channels_by_camera_slug"]["demo-02"]["result_jsonl_parse_error"] is None


def test_runtime_demo_dataset_endpoint_reports_missing_channel_artifacts_without_failing_the_manifest(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset_root = tmp_path / "runtime" / "demo" / "results"
    manifest_path = _write_manifest(
        dataset_root,
        channels=[
            {
                "camera_slug": "demo-01",
                "video_relpath": "videos/missing.mp4",
                "result_relpath": "results/missing.jsonl",
                "offset_ms": 0,
                "fps": 10.0,
            }
        ],
    )
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))

    client, headers = _build_operator_client(monkeypatch, tmp_path)

    response = client.get("/api/v1/system/runtime/demo-dataset", headers=headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload["channel_count"] == 1
    assert payload["channels_by_camera_slug"]["demo-01"]["result_jsonl_exists"] is False
    assert payload["channels_by_camera_slug"]["demo-01"]["result_jsonl_parse_status"] == "missing"
    assert payload["channels_by_camera_slug"]["demo-01"]["result_jsonl_parse_error"] is None
    assert payload["channels_by_camera_slug"]["demo-01"]["video_probe"] is None


def test_runtime_demo_dataset_endpoint_surfaces_malformed_jsonl_parse_errors_per_camera(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset_root = tmp_path / "runtime" / "demo" / "results"
    video_path = dataset_root / "videos" / "demo-01.mp4"
    result_path = dataset_root / "results" / "demo-01.jsonl"
    video_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    _write_source_video(video_path, fps=5.0, frame_count=10)
    result_path.write_text('{"frame_index":0}\n{broken json}\n', encoding="utf-8")

    manifest_path = _write_manifest(
        dataset_root,
        channels=[
            {
                "camera_slug": "demo-01",
                "video_relpath": "videos/demo-01.mp4",
                "result_relpath": "results/demo-01.jsonl",
                "offset_ms": 0,
                "fps": 5.0,
            }
        ],
    )
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))

    client, headers = _build_operator_client(monkeypatch, tmp_path)

    response = client.get("/api/v1/system/runtime/demo-dataset", headers=headers)

    assert response.status_code == 200
    channel_payload = response.json()["channels_by_camera_slug"]["demo-01"]
    assert channel_payload["result_jsonl_exists"] is True
    assert channel_payload["result_jsonl_parse_status"] == "invalid"
    assert "Malformed JSONL" in channel_payload["result_jsonl_parse_error"]
    assert "line 2" in channel_payload["result_jsonl_parse_error"]
    assert channel_payload["video_probe"] is not None


def test_runtime_demo_dataset_endpoint_requires_realtime_or_devices_access(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset_root = tmp_path / "runtime" / "demo" / "results"
    manifest_path = _write_manifest(
        dataset_root,
        channels=[
            {
                "camera_slug": "demo-01",
                "video_relpath": "videos/demo-01.mp4",
                "result_relpath": "results/demo-01.jsonl",
                "offset_ms": 0,
            }
        ],
    )
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))

    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)
    with SessionLocal() as session:
        seed_user(
            session,
            email="viewer@citymot.io",
            password="viewer-pass",
            display_name="Overview Viewer",
            permission_slugs=["overview:view"],
            role_slug="overview_viewer",
            role_name="Overview Viewer",
        )

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@citymot.io", "password": "viewer-pass"},
    )
    assert login_response.status_code == 200

    response = client.get(
        "/api/v1/system/runtime/demo-dataset",
        headers=bearer_headers(str(login_response.json()["access_token"])),
    )

    assert response.status_code == 403


def test_runtime_demo_dataset_endpoint_allows_devices_view_only_user(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset_root = tmp_path / "runtime" / "demo" / "results"
    manifest_path = _write_manifest(
        dataset_root,
        channels=[
            {
                "camera_slug": "demo-01",
                "video_relpath": "videos/demo-01.mp4",
                "result_relpath": "results/demo-01.jsonl",
                "offset_ms": 0,
            }
        ],
    )
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))

    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)
    with SessionLocal() as session:
        seed_user(
            session,
            email="device-viewer@citymot.io",
            password="viewer-pass",
            display_name="Device Viewer",
            permission_slugs=["devices:view"],
            role_slug="device_viewer",
            role_name="Device Viewer",
        )

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "device-viewer@citymot.io", "password": "viewer-pass"},
    )
    assert login_response.status_code == 200

    response = client.get(
        "/api/v1/system/runtime/demo-dataset",
        headers=bearer_headers(str(login_response.json()["access_token"])),
    )

    assert response.status_code == 200
    assert response.json()["dataset_slug"] == "phase8-demo14-boxmot-baseline"
