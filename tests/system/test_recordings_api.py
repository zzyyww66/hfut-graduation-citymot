from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api.db.models import Camera, RecordingSegment, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from apps.api.recordings import service as recordings_service
from tests.system.test_auth_api import (
    bearer_headers,
    build_client_with_seeded_canonical_roles,
    seed_canonical_role_user,
)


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


def build_admin_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[TestClient, dict[str, str]]:
    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@citymot.io", "password": "super-secret-pass"},
    )
    assert login_response.status_code == 200
    headers = bearer_headers(str(login_response.json()["access_token"]))
    return client, headers


def parse_api_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def create_camera(session: Session, *, slug: str, source_uri: str) -> Camera:
    camera = Camera(
        slug=slug,
        name=slug.replace("-", " ").title(),
        source_type="file",
        source_uri=source_uri,
    )
    session.add(camera)
    session.flush()
    return camera


def create_stream_session(session: Session, *, camera_id: int, source_uri: str) -> StreamSession:
    stream_session = StreamSession(
        camera_id=camera_id,
        status="stopped",
        health_state="stopped",
        reconnect_backoff_seconds=5,
        normalized_source={"source_type": "file", "resolved_uri": source_uri},
    )
    session.add(stream_session)
    session.flush()
    return stream_session


def add_segment(
    session: Session,
    *,
    camera_id: int,
    stream_session_id: int,
    segment_index: int,
    start_timestamp: datetime,
    end_timestamp: datetime,
    status: str,
    integrity_flag: str,
    local_path: Path,
    retention_expires_at: datetime | None = None,
    last_error: str | None = None,
) -> RecordingSegment:
    segment = RecordingSegment(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        segment_index=segment_index,
        start_timestamp=start_timestamp,
        end_timestamp=end_timestamp,
        local_path=str(local_path),
        container="jpeg_sequence",
        codec="jpeg",
        fps=4.0,
        frame_count=int(max((end_timestamp - start_timestamp).total_seconds(), 0.0) * 4),
        duration_seconds=max((end_timestamp - start_timestamp).total_seconds(), 0.0),
        status=status,
        integrity_flag=integrity_flag,
        retention_expires_at=retention_expires_at,
        last_error=last_error,
    )
    session.add(segment)
    session.flush()
    return segment


def test_list_camera_recording_statuses_only_materializes_latest_rows_per_camera(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    build_admin_client(monkeypatch, tmp_path)
    base = datetime(2026, 3, 29, 12, 0, tzinfo=UTC)

    with SessionLocal() as session:
        camera_ids: list[int] = []
        for index in range(1, 4):
            camera = create_camera(
                session,
                slug=f"recording-status-cam-{index:02d}",
                source_uri=str(tmp_path / f"recording-status-{index:02d}.mp4"),
            )
            stream_session = create_stream_session(
                session,
                camera_id=camera.id,
                source_uri=str(tmp_path / f"recording-status-{index:02d}.mp4"),
            )
            for segment_index in range(4):
                add_segment(
                    session,
                    camera_id=camera.id,
                    stream_session_id=stream_session.id,
                    segment_index=segment_index,
                    start_timestamp=base + timedelta(minutes=index, seconds=segment_index * 10),
                    end_timestamp=base + timedelta(minutes=index, seconds=(segment_index + 1) * 10),
                    status="finalized",
                    integrity_flag="ok",
                    local_path=tmp_path / f"recording-status-{index:02d}-{segment_index}",
                    retention_expires_at=base + timedelta(days=7, minutes=index, seconds=segment_index),
                )
            camera_ids.append(camera.id)
        session.commit()

    class LimitedScalarResult:
        def __init__(self, result, *, limit: int, label: str) -> None:
            self._result = result
            self._limit = limit
            self._label = label

        def __iter__(self):
            yielded = 0
            for item in self._result:
                yielded += 1
                if yielded > self._limit:
                    raise AssertionError(
                        f"{self._label} should not materialize more than {self._limit} recording rows"
                    )
                yield item

    with SessionLocal() as session:
        original_scalars = session.scalars

        def limiting_scalars(statement, *args, **kwargs):
            result = original_scalars(statement, *args, **kwargs)
            normalized = " ".join(str(statement).lower().split())
            if "from recording_segments" not in normalized:
                return result
            label = (
                "next-expiry query"
                if "retention_expires_at is not null" in normalized
                else "latest-segment query"
            )
            return LimitedScalarResult(result, limit=len(camera_ids), label=label)

        monkeypatch.setattr(session, "scalars", limiting_scalars)
        statuses = recordings_service.list_camera_recording_statuses(session, camera_ids)

    assert set(statuses) == set(camera_ids)
    assert all(status["latest_segment_status"] == "finalized" for status in statuses.values())


def test_recordings_segments_query_returns_overlapping_segments_gaps_and_status_summary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers = build_admin_client(monkeypatch, tmp_path)
    base = datetime(2026, 3, 29, 8, 0, tzinfo=UTC)

    with SessionLocal() as session:
        camera = create_camera(session, slug="recordings-cam-01", source_uri=str(tmp_path / "cam-01.mp4"))
        stream_session = create_stream_session(session, camera_id=camera.id, source_uri=str(tmp_path / "cam-01.mp4"))
        first_segment = add_segment(
            session,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            segment_index=0,
            start_timestamp=base - timedelta(seconds=5),
            end_timestamp=base + timedelta(seconds=10),
            status="finalized",
            integrity_flag="ok",
            local_path=tmp_path / "segment-0",
            retention_expires_at=base + timedelta(days=7),
        )
        failed_segment = add_segment(
            session,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            segment_index=1,
            start_timestamp=base + timedelta(seconds=20),
            end_timestamp=base + timedelta(seconds=30),
            status="failed",
            integrity_flag="missing_file",
            local_path=tmp_path / "segment-1",
            last_error="segment write failed",
        )
        session.commit()
        camera_id = camera.id
        first_segment_id = first_segment.id
        failed_segment_id = failed_segment.id

    response = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera_id,
            "start": "2026-03-29T08:00:00Z",
            "end": "2026-03-29T08:00:35Z",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert [segment["id"] for segment in payload["segments"]] == [first_segment_id, failed_segment_id]
    assert payload["status"]["camera_id"] == camera_id
    assert payload["status"]["health_state"] == "degraded"
    assert payload["status"]["latest_segment_id"] == failed_segment_id
    assert payload["status"]["latest_segment_status"] == "failed"
    assert payload["status"]["latest_integrity_flag"] == "missing_file"
    assert payload["status"]["latest_error"] == "segment write failed"
    assert payload["status"]["writer_active"] is False
    assert payload["status"]["retention_days"] == 7
    assert parse_api_datetime(payload["status"]["next_expiry_at"]) == base + timedelta(days=7)
    assert [
        (
            parse_api_datetime(gap["start_timestamp"]),
            parse_api_datetime(gap["end_timestamp"]),
            gap["reason"],
        )
        for gap in payload["gaps"]
    ] == [
        (
            base + timedelta(seconds=10),
            base + timedelta(seconds=20),
            "missing_coverage",
        ),
        (
            base + timedelta(seconds=20),
            base + timedelta(seconds=30),
            "degraded_segment",
        ),
        (
            base + timedelta(seconds=30),
            base + timedelta(seconds=35),
            "missing_coverage",
        ),
    ]


def test_recordings_segments_query_marks_non_ok_finalized_segment_as_degraded(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers = build_admin_client(monkeypatch, tmp_path)
    base = datetime(2026, 3, 29, 9, 0, tzinfo=UTC)

    with SessionLocal() as session:
        camera = create_camera(session, slug="integrity-cam-01", source_uri=str(tmp_path / "integrity.mp4"))
        stream_session = create_stream_session(
            session,
            camera_id=camera.id,
            source_uri=str(tmp_path / "integrity.mp4"),
        )
        add_segment(
            session,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            segment_index=0,
            start_timestamp=base,
            end_timestamp=base + timedelta(seconds=10),
            status="finalized",
            integrity_flag="truncated",
            local_path=tmp_path / "integrity-segment",
        )
        session.commit()
        camera_id = camera.id

    response = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera_id,
            "start": "2026-03-29T09:00:00Z",
            "end": "2026-03-29T09:00:15Z",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"]["health_state"] == "degraded"
    assert payload["status"]["latest_segment_status"] == "finalized"
    assert payload["status"]["latest_integrity_flag"] == "truncated"
    assert [
        (
            parse_api_datetime(gap["start_timestamp"]),
            parse_api_datetime(gap["end_timestamp"]),
            gap["reason"],
        )
        for gap in payload["gaps"]
    ] == [
        (
            base,
            base + timedelta(seconds=10),
            "degraded_segment",
        ),
        (
            base + timedelta(seconds=10),
            base + timedelta(seconds=15),
            "missing_coverage",
        ),
    ]


def test_recordings_routes_reject_unknown_camera_ids(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers = build_admin_client(monkeypatch, tmp_path)

    responses = [
        client.get("/api/v1/recordings/statuses", headers=headers, params={"camera_ids": 999}),
        client.get("/api/v1/recordings/cameras/999/status", headers=headers),
        client.get(
            "/api/v1/recordings/segments",
            headers=headers,
            params={
                "camera_id": 999,
                "start": "2026-03-29T09:00:00Z",
                "end": "2026-03-29T09:00:15Z",
            },
        ),
    ]

    assert [response.status_code for response in responses] == [404, 404, 404]
    assert [response.json()["detail"] for response in responses] == [
        "Camera 999 does not exist",
        "Camera 999 does not exist",
        "Camera 999 does not exist",
    ]


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2026-03-29T09:00:15Z", "2026-03-29T09:00:15Z"),
        ("2026-03-29T09:00:15Z", "2026-03-29T09:00:00Z"),
    ],
)
def test_recordings_segments_query_rejects_invalid_windows(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    start: str,
    end: str,
) -> None:
    client, headers = build_admin_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        camera = create_camera(session, slug="window-cam-01", source_uri=str(tmp_path / "window.mp4"))
        session.commit()
        camera_id = camera.id

    response = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera_id,
            "start": start,
            "end": end,
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "start must be before end"


def test_recordings_query_hides_expired_segments_unless_requested(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers = build_admin_client(monkeypatch, tmp_path)
    base = datetime(2026, 3, 28, 8, 0, tzinfo=UTC)

    with SessionLocal() as session:
        camera = create_camera(session, slug="expiry-cam-01", source_uri=str(tmp_path / "expiry.mp4"))
        stream_session = create_stream_session(session, camera_id=camera.id, source_uri=str(tmp_path / "expiry.mp4"))
        expired_segment = add_segment(
            session,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            segment_index=0,
            start_timestamp=base,
            end_timestamp=base + timedelta(seconds=10),
            status="expired",
            integrity_flag="ok",
            local_path=tmp_path / "expired-segment",
            retention_expires_at=base + timedelta(days=1),
        )
        session.commit()
        camera_id = camera.id
        expired_segment_id = expired_segment.id

    hidden = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera_id,
            "start": "2026-03-28T08:00:00Z",
            "end": "2026-03-28T08:00:15Z",
        },
    )
    shown = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera_id,
            "start": "2026-03-28T08:00:00Z",
            "end": "2026-03-28T08:00:15Z",
            "include_expired": "true",
        },
    )

    assert hidden.status_code == 200
    hidden_payload = hidden.json()
    assert hidden_payload["segments"] == []
    assert [
        (
            parse_api_datetime(gap["start_timestamp"]),
            parse_api_datetime(gap["end_timestamp"]),
            gap["reason"],
        )
        for gap in hidden_payload["gaps"]
    ] == [
        (
            base,
            base + timedelta(seconds=15),
            "missing_coverage",
        ),
    ]

    assert shown.status_code == 200
    shown_payload = shown.json()
    assert [segment["id"] for segment in shown_payload["segments"]] == [expired_segment_id]
    assert shown_payload["status"]["latest_segment_status"] == "expired"
    assert [
        (
            parse_api_datetime(gap["start_timestamp"]),
            parse_api_datetime(gap["end_timestamp"]),
            gap["reason"],
        )
        for gap in shown_payload["gaps"]
    ] == [
        (
            base + timedelta(seconds=10),
            base + timedelta(seconds=15),
            "missing_coverage",
        ),
    ]


def test_recordings_segments_query_hides_expired_status_summary_unless_requested(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers = build_admin_client(monkeypatch, tmp_path)
    base = datetime(2026, 3, 28, 12, 0, tzinfo=UTC)

    with SessionLocal() as session:
        camera = create_camera(session, slug="expired-status-cam-01", source_uri=str(tmp_path / "expired-status.mp4"))
        stream_session = create_stream_session(
            session,
            camera_id=camera.id,
            source_uri=str(tmp_path / "expired-status.mp4"),
        )
        expired_segment = add_segment(
            session,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            segment_index=0,
            start_timestamp=base,
            end_timestamp=base + timedelta(seconds=10),
            status="expired",
            integrity_flag="ok",
            local_path=tmp_path / "expired-status-segment",
            retention_expires_at=base + timedelta(days=1),
            last_error="expired segment metadata",
        )
        session.commit()
        camera_id = camera.id
        expired_segment_id = expired_segment.id

    hidden = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera_id,
            "start": "2026-03-28T12:00:00Z",
            "end": "2026-03-28T12:00:15Z",
        },
    )
    shown = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera_id,
            "start": "2026-03-28T12:00:00Z",
            "end": "2026-03-28T12:00:15Z",
            "include_expired": "true",
        },
    )

    assert hidden.status_code == 200
    hidden_status = hidden.json()["status"]
    assert hidden_status["camera_id"] == camera_id
    assert hidden_status["health_state"] == "idle"
    assert hidden_status["latest_segment_id"] is None
    assert hidden_status["latest_segment_status"] is None
    assert hidden_status["latest_integrity_flag"] is None
    assert hidden_status["latest_error"] is None
    assert hidden_status["last_finalized_at"] is None
    assert hidden_status["next_expiry_at"] is None

    assert shown.status_code == 200
    shown_status = shown.json()["status"]
    assert shown_status["latest_segment_id"] == expired_segment_id
    assert shown_status["latest_segment_status"] == "expired"
    assert shown_status["latest_integrity_flag"] == "ok"
    assert shown_status["latest_error"] == "expired segment metadata"
    assert parse_api_datetime(shown_status["last_finalized_at"]) == base + timedelta(seconds=10)
    assert parse_api_datetime(shown_status["next_expiry_at"]) is None


def test_recordings_status_endpoints_return_per_camera_status(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers = build_admin_client(monkeypatch, tmp_path)
    base = datetime(2026, 3, 29, 10, 0, tzinfo=UTC)

    with SessionLocal() as session:
        first_camera = create_camera(session, slug="status-cam-01", source_uri=str(tmp_path / "status-01.mp4"))
        first_stream = create_stream_session(
            session,
            camera_id=first_camera.id,
            source_uri=str(tmp_path / "status-01.mp4"),
        )
        failed_segment = add_segment(
            session,
            camera_id=first_camera.id,
            stream_session_id=first_stream.id,
            segment_index=0,
            start_timestamp=base,
            end_timestamp=base + timedelta(seconds=10),
            status="failed",
            integrity_flag="corrupt",
            local_path=tmp_path / "status-segment-0",
            retention_expires_at=base + timedelta(days=7),
            last_error="disk full",
        )
        second_camera = create_camera(session, slug="status-cam-02", source_uri=str(tmp_path / "status-02.mp4"))
        session.commit()
        first_camera_id = first_camera.id
        second_camera_id = second_camera.id
        failed_segment_id = failed_segment.id

    status_response = client.get(f"/api/v1/recordings/cameras/{first_camera_id}/status", headers=headers)
    statuses_response = client.get(
        "/api/v1/recordings/statuses",
        headers=headers,
        params=[("camera_ids", first_camera_id), ("camera_ids", second_camera_id)],
    )

    assert status_response.status_code == 200
    status_payload = status_response.json()
    assert status_payload["camera_id"] == first_camera_id
    assert status_payload["health_state"] == "degraded"
    assert status_payload["latest_segment_id"] == failed_segment_id
    assert status_payload["latest_segment_status"] == "failed"
    assert status_payload["latest_integrity_flag"] == "corrupt"
    assert status_payload["latest_error"] == "disk full"
    assert status_payload["writer_active"] is False
    assert parse_api_datetime(status_payload["last_finalized_at"]) == base + timedelta(seconds=10)
    assert parse_api_datetime(status_payload["next_expiry_at"]) == base + timedelta(days=7)

    assert statuses_response.status_code == 200
    statuses_payload = statuses_response.json()
    assert [item["camera_id"] for item in statuses_payload] == [first_camera_id, second_camera_id]
    assert statuses_payload[0]["health_state"] == "degraded"
    assert statuses_payload[0]["latest_segment_id"] == failed_segment_id
    assert statuses_payload[1]["health_state"] == "idle"
    assert statuses_payload[1]["latest_segment_id"] is None
    assert statuses_payload[1]["latest_segment_status"] is None
    assert statuses_payload[1]["next_expiry_at"] is None


def test_recordings_routes_require_devices_view_permission(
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
    headers = bearer_headers(str(login_response.json()["access_token"]))

    responses = [
        client.get("/api/v1/recordings/statuses", headers=headers, params={"camera_ids": 1}),
        client.get("/api/v1/recordings/cameras/1/status", headers=headers),
        client.get(
            "/api/v1/recordings/segments",
            headers=headers,
            params={
                "camera_id": 1,
                "start": "2026-03-29T08:00:00Z",
                "end": "2026-03-29T08:00:15Z",
            },
        ),
    ]

    assert [response.status_code for response in responses] == [403, 403, 403]
