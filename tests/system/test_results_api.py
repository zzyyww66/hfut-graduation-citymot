from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api.db.models import Camera, EdgeNode, RecordingSegment, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from tests.system.test_auth_api import bearer_headers, seed_user
from tests.system.test_devices_api import create_system_admin_client

EDGE_HEADERS = {"Authorization": "Bearer phase5-edge-token"}


@pytest.fixture(autouse=True)
def reset_runtime_manager() -> None:
    reset_ingestion_runtime_manager()
    yield
    reset_ingestion_runtime_manager()


@pytest.fixture(autouse=True)
def restore_session_local_bind() -> None:
    original_bind = SessionLocal.kw.get("bind")
    yield
    SessionLocal.configure(bind=original_bind)


def seed_result_targets() -> tuple[int, int]:
    with SessionLocal() as session:
        edge_node = EdgeNode(slug="api-node", name="API Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "simulated_edge",
                "resolved_uri": "videos/demo-01.mp4",
                "health_state": "healthy",
                "last_error": None,
            },
        )
        recording_segment = RecordingSegment(
            camera=camera,
            stream_session=stream_session,
            segment_index=0,
            start_timestamp=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end_timestamp=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
            local_path="runtime/recordings/demo-01/segment-000000",
            container="jpeg_sequence",
            codec="jpeg",
            fps=25.0,
            frame_count=25,
            duration_seconds=1.0,
            status="finalized",
            integrity_flag="ok",
        )
        session.add_all([edge_node, camera, stream_session, recording_segment])
        session.commit()
        return camera.id, stream_session.id


def build_ingest_payload(
    camera_id: int,
    stream_session_id: int,
    *,
    result_source_type: str = "realtime",
    result_version_slug: str | None = None,
    batch_sequence: int = 1,
    track_id: int = 7,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "camera_id": camera_id,
        "camera_slug": "demo-01",
        "stream_session_id": stream_session_id,
        "dataset_slug": "phase8-demo14-boxmot-baseline",
        "dataset_started_at": "2026-03-30T08:30:00Z",
        "result_source_type": result_source_type,
        "channel_offset_ms": 0,
        "batch_sequence": batch_sequence,
        "frames": [
            {
                "frame_index": batch_sequence,
                "frame_timestamp_ms": 40,
                "detections": [{"bbox": [10, 20, 30, 40], "score": 0.9, "class_id": 0}],
                "tracks": [{"track_id": track_id, "bbox": [10, 20, 30, 40], "score": 0.88, "class_id": 0}],
                "track_points": [{"track_id": track_id, "anchor_x": 20.0, "anchor_y": 40.0}],
                "events": [],
            }
        ],
    }
    if result_version_slug is not None:
        payload["result_version_slug"] = result_version_slug
    return payload


def create_viewer_client(
    client: TestClient,
    *,
    email: str = "viewer@citymot.io",
    password: str = "viewer-pass",
    permission_slugs: list[str] | None = None,
) -> dict[str, str]:
    with SessionLocal() as session:
        seed_user(
            session,
            email=email,
            password=password,
            display_name="Results Viewer",
            permission_slugs=permission_slugs or ["overview:view"],
            role_slug="results_viewer",
            role_name="Results Viewer",
        )

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login_response.status_code == 200
    return bearer_headers(str(login_response.json()["access_token"]))


def test_result_ingest_route_requires_edge_token(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, _ = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()
    payload = build_ingest_payload(camera_id, stream_session_id)

    missing_auth = client.post("/api/v1/results/ingest/batches", json=payload)
    invalid_auth = client.post(
        "/api/v1/results/ingest/batches",
        headers={"Authorization": "Bearer wrong-token"},
        json=payload,
    )

    assert missing_auth.status_code == 401
    assert missing_auth.json()["detail"] == "Not authenticated"
    assert invalid_auth.status_code == 401
    assert invalid_auth.json()["detail"] == "Invalid edge ingest token"


def test_result_ingest_route_accepts_documented_default_edge_token_when_env_override_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("CITYMOT_EDGE_INGEST_TOKEN", raising=False)
    client, _ = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()

    response = client.post(
        "/api/v1/results/ingest/batches",
        headers={"Authorization": "Bearer dev-phase5-edge-token"},
        json=build_ingest_payload(camera_id, stream_session_id),
    )

    assert response.status_code == 202
    assert response.json()["status"] == "accepted"
    assert response.json()["result_version_slug"] == "realtime"


def test_result_ingest_route_returns_503_when_edge_token_is_blank(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "")
    client, _ = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()

    response = client.post(
        "/api/v1/results/ingest/batches",
        headers={"Authorization": "Bearer any-token"},
        json=build_ingest_payload(camera_id, stream_session_id),
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Edge ingest authentication is not configured"


def test_result_ingest_route_returns_conflicts_for_unknown_stream_session_and_camera_slug_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, _ = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()

    unknown_stream_session = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(camera_id, stream_session_id=999),
    )
    camera_slug_mismatch = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json={**build_ingest_payload(camera_id, stream_session_id), "camera_slug": "wrong-camera"},
    )

    assert unknown_stream_session.status_code == 409
    assert "Stream session 999" in unknown_stream_session.json()["detail"]
    assert camera_slug_mismatch.status_code == 409
    assert "Camera slug" in camera_slug_mismatch.json()["detail"]


def test_result_ingest_route_accepts_edge_batches_and_returns_result_version_info(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, _ = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()

    response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(camera_id, stream_session_id),
    )

    assert response.status_code == 202
    assert response.json()["status"] == "accepted"
    assert response.json()["result_version_id"] is not None
    assert response.json()["result_version_slug"] == "realtime"


def test_result_query_routes_require_realtime_view_permission_and_return_version_aware_data(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()

    old_result = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(
            camera_id,
            stream_session_id,
            result_source_type="offline_reanalysis",
            result_version_slug="offline-v1",
            track_id=11,
        ),
    )
    assert old_result.status_code == 202
    new_result = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(
            camera_id,
            stream_session_id,
            result_source_type="offline_reanalysis",
            result_version_slug="offline-v2",
            batch_sequence=2,
            track_id=22,
        ),
    )
    assert new_result.status_code == 202

    insufficient_headers = create_viewer_client(client)
    statuses_forbidden = client.get(
        "/api/v1/results/statuses",
        headers=insufficient_headers,
        params={"camera_ids": camera_id},
    )
    overlay_forbidden = client.get(
        f"/api/v1/results/cameras/{camera_id}/overlay",
        headers=insufficient_headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
        },
    )
    coverage_forbidden = client.get(
        f"/api/v1/results/cameras/{camera_id}/coverage",
        headers=insufficient_headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
        },
    )

    assert statuses_forbidden.status_code == 403
    assert overlay_forbidden.status_code == 403
    assert coverage_forbidden.status_code == 403

    admin_headers = bearer_headers(access_token)
    default_statuses = client.get(
        "/api/v1/results/statuses",
        headers=admin_headers,
        params={"camera_ids": camera_id},
    )
    default_overlay = client.get(
        f"/api/v1/results/cameras/{camera_id}/overlay",
        headers=admin_headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
        },
    )
    default_coverage = client.get(
        f"/api/v1/results/cameras/{camera_id}/coverage",
        headers=admin_headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
        },
    )
    statuses = client.get(
        "/api/v1/results/statuses",
        headers=admin_headers,
        params={"camera_ids": camera_id, "result_version_id": old_result.json()["result_version_id"]},
    )
    overlay = client.get(
        f"/api/v1/results/cameras/{camera_id}/overlay",
        headers=admin_headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
            "result_version_id": old_result.json()["result_version_id"],
        },
    )
    coverage = client.get(
        f"/api/v1/results/cameras/{camera_id}/coverage",
        headers=admin_headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
            "result_version_id": old_result.json()["result_version_id"],
        },
    )
    latest_offline_statuses = client.get(
        "/api/v1/results/statuses",
        headers=admin_headers,
        params={"camera_ids": camera_id, "result_version_id": new_result.json()["result_version_id"]},
    )

    assert default_statuses.status_code == 200
    assert default_statuses.json()[0]["result_version_slug"] == "realtime"
    assert default_statuses.json()[0]["latest_batch_sequence"] is None
    assert default_overlay.status_code == 200
    assert default_overlay.json()["result_version_slug"] == "realtime"
    assert default_overlay.json()["frames"] == []
    assert default_coverage.status_code == 200
    assert default_coverage.json()["result_version_slug"] == "realtime"
    assert default_coverage.json()["frame_count"] == 0
    assert statuses.status_code == 200
    assert statuses.json()[0]["result_version_slug"] == "offline-v1"
    assert statuses.json()[0]["latest_batch_sequence"] == 1
    assert overlay.status_code == 200
    assert overlay.json()["result_version_slug"] == "offline-v1"
    assert overlay.json()["frames"][0]["tracks"][0]["track_id"] == 11
    assert coverage.status_code == 200
    assert coverage.json()["result_version_slug"] == "offline-v1"
    assert coverage.json()["frame_count"] == 1
    assert coverage.json()["aligned_frame_count"] == 1
    assert latest_offline_statuses.status_code == 200
    assert latest_offline_statuses.json()[0]["result_version_slug"] == "offline-v2"
    assert latest_offline_statuses.json()[0]["latest_batch_sequence"] == 2


def test_result_ingest_route_accepts_stopped_stream_sessions_for_demo_replay(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Realtime and offline_reanalysis batches stay acceptable when the session is stopped.

    Demo datasets cycle through EOF/reconnect pairs: a simulated edge source
    briefly transitions to ``stopped`` between loops, and edge devices can
    still have in-flight batches during that window. Rejecting them would
    drop frames during every demo cycle, so both valid source types are
    exempt from the active-session check in ``results/service.py``.
    """

    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, _ = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()
    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        assert stream_session is not None
        stream_session.status = "stopped"
        stream_session.stopped_at = datetime(2026, 3, 30, 8, 31, tzinfo=UTC)
        session.commit()

    response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(camera_id, stream_session_id),
    )

    assert response.status_code == 202


def test_result_statuses_include_runtime_snapshot_fields_when_available(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()

    accepted = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(camera_id, stream_session_id),
    )
    assert accepted.status_code == 202

    class RuntimeManagerStub:
        @staticmethod
        def get_result_snapshot(requested_camera_id: int):
            assert requested_camera_id == camera_id
            return SimpleNamespace(
                dataset_slug="city-demo-runtime",
                replay_state="running",
                publisher_active=True,
                last_publish_error="runtime warning",
            )

    monkeypatch.setattr(
        "apps.api.routes.results.get_ingestion_runtime_manager",
        lambda: RuntimeManagerStub(),
    )

    response = client.get(
        "/api/v1/results/statuses",
        headers=bearer_headers(access_token),
        params={"camera_ids": camera_id},
    )

    assert response.status_code == 200
    assert response.json()[0]["dataset_slug"] == "city-demo-runtime"
    assert response.json()[0]["replay_state"] == "running"
    assert response.json()[0]["publisher_active"] is True
    assert response.json()[0]["latest_error"] == "runtime warning"


def test_result_statuses_reject_unknown_camera_ids(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    response = client.get(
        "/api/v1/results/statuses",
        headers=headers,
        params={"camera_ids": 999},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Camera 999 does not exist"


def test_result_overlay_rejects_unknown_camera_ids(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    response = client.get(
        "/api/v1/results/cameras/999/overlay",
        headers=headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Camera 999 does not exist"


def test_result_coverage_rejects_unknown_camera_ids(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    response = client.get(
        "/api/v1/results/cameras/999/coverage",
        headers=headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Camera 999 does not exist"


def test_result_query_routes_reject_invalid_result_version_ids(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, _ = seed_result_targets()
    headers = bearer_headers(access_token)

    statuses = client.get(
        "/api/v1/results/statuses",
        headers=headers,
        params={"camera_ids": camera_id, "result_version_id": 999},
    )
    overlay = client.get(
        f"/api/v1/results/cameras/{camera_id}/overlay",
        headers=headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
            "result_version_id": 999,
        },
    )
    coverage = client.get(
        f"/api/v1/results/cameras/{camera_id}/coverage",
        headers=headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
            "result_version_id": 999,
        },
    )

    assert statuses.status_code == 404
    assert statuses.json()["detail"] == "Result version 999 does not exist"
    assert overlay.status_code == 404
    assert overlay.json()["detail"] == "Result version 999 does not exist"
    assert coverage.status_code == 404
    assert coverage.json()["detail"] == "Result version 999 does not exist"
