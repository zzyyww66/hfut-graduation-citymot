from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from apps.api.analysis.binding_service import sync_stream_session_analysis_binding
from apps.api.devices import adapters as device_adapters
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from apps.api.db.models import AnalysisResultVersion, Camera, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.routes import devices as device_routes
from tests.system.test_auth_api import (
    bearer_headers,
    build_client_with_seeded_canonical_roles,
    seed_canonical_role_user,
    seed_user,
)


@pytest.fixture(autouse=True)
def reset_runtime_manager() -> None:
    reset_ingestion_runtime_manager()
    yield
    reset_ingestion_runtime_manager()


def create_system_admin_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[TestClient, str]:
    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@citymot.io", "password": "super-secret-pass"},
    )
    assert login_response.status_code == 200
    return client, str(login_response.json()["access_token"])


def set_analysis_binding_state(
    session,
    *,
    stream_session: StreamSession,
    analysis_state: str,
    analysis_origin: str | None,
    active_result_version_id: int | None,
    active_analysis_job_id: int | None,
    analysis_failure_stage: str | None,
    analysis_failure_reason: str | None,
) -> None:
    sync_stream_session_analysis_binding(
        session,
        stream_session=stream_session,
        active_result_version_id=active_result_version_id,
        active_analysis_job_id=active_analysis_job_id,
        binding_source=analysis_origin,
        binding_status=analysis_state,
        failure_stage=analysis_failure_stage,
        failure_reason=analysis_failure_reason,
    )


def test_system_admin_can_manage_devices_and_stream_sessions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    video_file = tmp_path / "cam-01.mp4"
    video_file.write_bytes(b"video")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    created_edge_node = client.post(
        "/api/v1/devices/edge-nodes",
        headers=headers,
        json={"slug": "lab-node", "name": "Lab Node", "node_type": "single_machine"},
    )
    assert created_edge_node.status_code == 201
    edge_node_id = created_edge_node.json()["id"]

    listed_edge_nodes = client.get("/api/v1/devices/edge-nodes", headers=headers)
    assert listed_edge_nodes.status_code == 200
    assert [node["slug"] for node in listed_edge_nodes.json()] == ["lab-node"]

    updated_edge_node = client.patch(
        f"/api/v1/devices/edge-nodes/{edge_node_id}",
        headers=headers,
        json={"name": "Lab Node Updated", "description": "Main ingest node"},
    )
    assert updated_edge_node.status_code == 200
    assert updated_edge_node.json()["name"] == "Lab Node Updated"
    assert updated_edge_node.json()["description"] == "Main ingest node"

    created_camera = client.post(
        "/api/v1/devices/cameras",
        headers=headers,
        json={
            "slug": "cam-01",
            "name": "Camera 01",
            "edge_node_id": edge_node_id,
            "source_type": "file",
            "source_uri": str(video_file),
        },
    )
    assert created_camera.status_code == 201
    camera_id = created_camera.json()["id"]
    assert created_camera.json()["status"] == "idle"

    listed_cameras = client.get("/api/v1/devices/cameras", headers=headers)
    assert listed_cameras.status_code == 200
    assert [camera["slug"] for camera in listed_cameras.json()] == ["cam-01"]

    updated_camera = client.patch(
        f"/api/v1/devices/cameras/{camera_id}",
        headers=headers,
        json={"name": "Camera 01 Updated"},
    )
    assert updated_camera.status_code == 200
    assert updated_camera.json()["name"] == "Camera 01 Updated"

    started_session = client.post(f"/api/v1/devices/cameras/{camera_id}/start", headers=headers)
    assert started_session.status_code == 200
    assert started_session.json()["camera_id"] == camera_id
    assert started_session.json()["status"] == "running"
    assert started_session.json()["health_state"] == "healthy"
    assert started_session.json()["last_heartbeat_at"] is not None

    listed_stream_sessions = client.get("/api/v1/devices/stream-sessions", headers=headers)
    assert listed_stream_sessions.status_code == 200
    assert len(listed_stream_sessions.json()) == 1
    assert listed_stream_sessions.json()[0]["camera_id"] == camera_id
    assert listed_stream_sessions.json()[0]["status"] == "running"
    assert listed_stream_sessions.json()[0]["last_heartbeat_at"] is not None

    stopped_session = client.post(f"/api/v1/devices/cameras/{camera_id}/stop", headers=headers)
    assert stopped_session.status_code == 200
    assert stopped_session.json()["id"] == started_session.json()["id"]
    assert stopped_session.json()["status"] == "stopped"
    assert stopped_session.json()["stopped_at"] is not None

    listed_stopped_sessions = client.get("/api/v1/devices/stream-sessions", headers=headers)
    assert listed_stopped_sessions.status_code == 200
    assert len(listed_stopped_sessions.json()) == 1
    assert listed_stopped_sessions.json()[0]["status"] == "stopped"

    deleted_camera = client.delete(f"/api/v1/devices/cameras/{camera_id}", headers=headers)
    assert deleted_camera.status_code == 204

    deleted_edge_node = client.delete(f"/api/v1/devices/edge-nodes/{edge_node_id}", headers=headers)
    assert deleted_edge_node.status_code == 204


def test_devices_routes_require_devices_view_permission(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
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
    access_token = str(login_response.json()["access_token"])

    response = client.get("/api/v1/devices/edge-nodes", headers=bearer_headers(access_token))

    assert response.status_code == 403


def test_device_viewers_can_read_but_cannot_mutate_device_resources(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    video_file = tmp_path / "readonly-cam.mp4"
    video_file.write_bytes(b"video")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    admin_headers = bearer_headers(access_token)

    created_camera = client.post(
        "/api/v1/devices/cameras",
        headers=admin_headers,
        json={
            "slug": "readonly-cam",
            "name": "Read Only Camera",
            "source_type": "file",
            "source_uri": str(video_file),
        },
    )
    assert created_camera.status_code == 201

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

    viewer_login = client.post(
        "/api/v1/auth/login",
        json={"email": "device-viewer@citymot.io", "password": "viewer-pass"},
    )
    assert viewer_login.status_code == 200
    viewer_headers = bearer_headers(str(viewer_login.json()["access_token"]))

    list_response = client.get("/api/v1/devices/cameras", headers=viewer_headers)
    assert list_response.status_code == 200
    assert [camera["slug"] for camera in list_response.json()] == ["readonly-cam"]

    create_response = client.post(
        "/api/v1/devices/edge-nodes",
        headers=viewer_headers,
        json={"slug": "should-fail", "name": "Should Fail", "node_type": "single_machine"},
    )
    assert create_response.status_code == 403

    start_response = client.post(
        f"/api/v1/devices/cameras/{created_camera.json()['id']}/start",
        headers=viewer_headers,
    )
    assert start_response.status_code == 403


def test_create_camera_rejects_missing_edge_node(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    video_file = tmp_path / "missing-node.mp4"
    video_file.write_bytes(b"video")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)

    response = client.post(
        "/api/v1/devices/cameras",
        headers=bearer_headers(access_token),
        json={
            "slug": "cam-missing-node",
            "name": "Camera Missing Node",
            "edge_node_id": 999,
            "source_type": "file",
            "source_uri": str(video_file),
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Edge node 999 does not exist"


def test_update_camera_rejects_missing_edge_node(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    video_file = tmp_path / "update-missing-node.mp4"
    video_file.write_bytes(b"video")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    created_camera = client.post(
        "/api/v1/devices/cameras",
        headers=headers,
        json={
            "slug": "cam-update-missing-node",
            "name": "Camera Update Missing Node",
            "source_type": "file",
            "source_uri": str(video_file),
        },
    )
    assert created_camera.status_code == 201

    response = client.patch(
        f"/api/v1/devices/cameras/{created_camera.json()['id']}",
        headers=headers,
        json={"edge_node_id": 999},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Edge node 999 does not exist"


def test_create_edge_node_rejects_duplicate_slug_with_conflict(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    first_response = client.post(
        "/api/v1/devices/edge-nodes",
        headers=headers,
        json={"slug": "duplicate-node", "name": "Duplicate Node", "node_type": "single_machine"},
    )
    assert first_response.status_code == 201

    duplicate_response = client.post(
        "/api/v1/devices/edge-nodes",
        headers=headers,
        json={"slug": "duplicate-node", "name": "Duplicate Node 2", "node_type": "single_machine"},
    )

    assert duplicate_response.status_code == 409


def test_create_camera_rejects_duplicate_slug_with_conflict(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    video_file = tmp_path / "duplicate-camera.mp4"
    video_file.write_bytes(b"video")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    first_response = client.post(
        "/api/v1/devices/cameras",
        headers=headers,
        json={
            "slug": "duplicate-camera",
            "name": "Duplicate Camera",
            "source_type": "file",
            "source_uri": str(video_file),
        },
    )
    assert first_response.status_code == 201

    duplicate_response = client.post(
        "/api/v1/devices/cameras",
        headers=headers,
        json={
            "slug": "duplicate-camera",
            "name": "Duplicate Camera 2",
            "source_type": "file",
            "source_uri": str(video_file),
        },
    )

    assert duplicate_response.status_code == 409


def test_update_running_camera_rejects_source_changes_with_conflict(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    original_video = tmp_path / "running-camera-original.mp4"
    original_video.write_bytes(b"video")
    replacement_video = tmp_path / "running-camera-replacement.mp4"
    replacement_video.write_bytes(b"video")

    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    created_camera = client.post(
        "/api/v1/devices/cameras",
        headers=headers,
        json={
            "slug": "running-camera",
            "name": "Running Camera",
            "source_type": "file",
            "source_uri": str(original_video),
        },
    )
    assert created_camera.status_code == 201
    camera_id = created_camera.json()["id"]

    started_session = client.post(f"/api/v1/devices/cameras/{camera_id}/start", headers=headers)
    assert started_session.status_code == 200
    assert started_session.json()["normalized_source"]["resolved_uri"] == str(original_video)

    blocked_update = client.patch(
        f"/api/v1/devices/cameras/{camera_id}",
        headers=headers,
        json={"source_uri": str(replacement_video)},
    )

    assert blocked_update.status_code == 409
    assert (
        blocked_update.json()["detail"]
        == f"Camera {camera_id} has an active stream session; stop it before changing source settings"
    )

    listed_cameras = client.get("/api/v1/devices/cameras", headers=headers)
    assert listed_cameras.status_code == 200
    assert listed_cameras.json()[0]["source_uri"] == str(original_video)
    assert listed_cameras.json()[0]["status"] == "running"

    listed_stream_sessions = client.get("/api/v1/devices/stream-sessions", headers=headers)
    assert listed_stream_sessions.status_code == 200
    assert listed_stream_sessions.json()[0]["normalized_source"]["resolved_uri"] == str(
        original_video
    )


def test_devices_stream_session_routes_prefer_binding_state_over_stale_legacy_fields(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    video_file = tmp_path / "binding-devices.mp4"
    video_file.write_bytes(b"video")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    created_camera = client.post(
        "/api/v1/devices/cameras",
        headers=headers,
        json={
            "slug": "binding-devices",
            "name": "Binding Devices Camera",
            "source_type": "file",
            "source_uri": str(video_file),
        },
    )
    assert created_camera.status_code == 201
    camera_id = created_camera.json()["id"]

    started_session = client.post(f"/api/v1/devices/cameras/{camera_id}/start", headers=headers)
    assert started_session.status_code == 200
    stream_session_id = started_session.json()["id"]

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        assert stream_session is not None
        result_version = AnalysisResultVersion(
            slug="devices-binding-version",
            source_type="realtime",
            display_name="Devices Binding Version",
            is_active=True,
        )
        session.add(result_version)
        session.flush()

        set_analysis_binding_state(
            session,
            stream_session=stream_session,
            analysis_state="ready_with_overlay",
            analysis_origin="reused_realtime",
            active_result_version_id=result_version.id,
            active_analysis_job_id=None,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )
        stream_session.analysis_state = "stopped"
        stream_session.analysis_origin = None
        stream_session.active_result_version_id = None
        stream_session.active_analysis_job_id = None
        session.commit()

    listed_stream_sessions = client.get("/api/v1/devices/stream-sessions", headers=headers)

    assert listed_stream_sessions.status_code == 200
    listed_session = listed_stream_sessions.json()[0]
    assert listed_session["analysis_state"] == "ready_with_overlay"
    assert listed_session["analysis_origin"] == "reused_realtime"
    assert listed_session["active_result_version_id"] is not None

    stopped_session = client.post(f"/api/v1/devices/cameras/{camera_id}/stop", headers=headers)

    assert stopped_session.status_code == 200
    assert stopped_session.json()["analysis_state"] == "ready_with_overlay"
    assert stopped_session.json()["analysis_origin"] == "reused_realtime"
    assert stopped_session.json()["active_result_version_id"] == listed_session["active_result_version_id"]


def test_devices_start_route_prefers_binding_state_over_stale_legacy_fields(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    with SessionLocal() as session:
        camera = Camera(
            slug="binding-start-camera",
            name="Binding Start Camera",
            source_type="file",
            source_uri=str(tmp_path / "binding-start.mp4"),
            status="idle",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "file",
                "resolved_uri": str(tmp_path / "binding-start.mp4"),
                "health_state": "healthy",
                "last_error": None,
            },
        )
        session.add_all([camera, stream_session])
        session.flush()
        result_version = AnalysisResultVersion(
            slug="devices-start-binding-version",
            source_type="realtime",
            display_name="Devices Start Binding Version",
            is_active=True,
        )
        session.add(result_version)
        session.flush()

        set_analysis_binding_state(
            session,
            stream_session=stream_session,
            analysis_state="starting_analysis",
            analysis_origin="auto_startup",
            active_result_version_id=result_version.id,
            active_analysis_job_id=None,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )
        stream_session.analysis_state = "stopped"
        stream_session.analysis_origin = None
        stream_session.active_result_version_id = None
        stream_session.active_analysis_job_id = None
        session.commit()
        camera_id = camera.id
        stream_session_id = stream_session.id

    monkeypatch.setattr(
        device_routes,
        "start_stream_session",
        lambda db, camera_id: db.get(StreamSession, stream_session_id),
    )

    response = client.post(f"/api/v1/devices/cameras/{camera_id}/start", headers=headers)

    assert response.status_code == 200
    assert response.json()["analysis_state"] == "starting_analysis"
    assert response.json()["analysis_origin"] == "auto_startup"
    assert response.json()["active_result_version_id"] is not None
    assert response.json()["active_analysis_job_id"] is None


def test_devices_start_route_returns_service_unavailable_when_start_times_out(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    video_file = tmp_path / "start-timeout.mp4"
    video_file.write_bytes(b"video")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    created_camera = client.post(
        "/api/v1/devices/cameras",
        headers=headers,
        json={
            "slug": "start-timeout-camera",
            "name": "Start Timeout Camera",
            "source_type": "file",
            "source_uri": str(video_file),
        },
    )
    assert created_camera.status_code == 201
    camera_id = created_camera.json()["id"]

    def raise_timeout(db, requested_camera_id: int):
        del db
        raise TimeoutError(f"Timed out waiting for camera {requested_camera_id} to start")

    monkeypatch.setattr(
        device_routes,
        "start_stream_session",
        raise_timeout,
    )

    response = client.post(f"/api/v1/devices/cameras/{camera_id}/start", headers=headers)

    assert response.status_code == 503
    assert response.json()["detail"] == f"Timed out waiting for camera {camera_id} to start"
