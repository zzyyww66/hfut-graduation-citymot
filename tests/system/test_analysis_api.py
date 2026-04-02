from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from tests.system.test_history_api import HISTORY_ANCHOR_AT, _format_api_datetime, seed_history_window
from tests.system.test_realtime_api import build_operator_client


def test_history_analysis_job_routes_create_list_and_read_jobs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(
        client,
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
    )

    create_response = client.post(
        "/api/v1/history/analysis-jobs",
        headers=headers,
        json={
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_ANCHOR_AT - timedelta(seconds=6)),
            "window_end": _format_api_datetime(HISTORY_ANCHOR_AT + timedelta(seconds=6)),
            "base_result_version_id": base_result_version_id,
            "requested_note": "phase8 smoke test",
        },
    )

    assert create_response.status_code == 202
    created_job = create_response.json()
    assert created_job["status"] == "queued"
    assert created_job["job_type"] == "offline_reanalysis"
    assert created_job["target_result_version"]["source_type"] == "offline_reanalysis"

    list_response = client.get("/api/v1/history/analysis-jobs", headers=headers)
    assert list_response.status_code == 200
    assert list_response.json()[0]["id"] == created_job["id"]

    detail_response = client.get(f"/api/v1/history/analysis-jobs/{created_job['id']}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["id"] == created_job["id"]


def test_history_analysis_job_create_rejects_windows_without_recording_coverage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, headers, camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    missing_anchor = HISTORY_ANCHOR_AT + timedelta(hours=1)

    response = client.post(
        "/api/v1/history/analysis-jobs",
        headers=headers,
        json={
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(missing_anchor),
            "window_start": _format_api_datetime(missing_anchor - timedelta(seconds=6)),
            "window_end": _format_api_datetime(missing_anchor + timedelta(seconds=6)),
        },
    )

    assert response.status_code == 422
    assert "recording coverage" in response.json()["detail"].lower()
