from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.api.settings import Settings, get_settings


def build_client() -> tuple[TestClient, Settings]:
    get_settings.cache_clear()
    app = create_app()
    settings = get_settings()
    return TestClient(app), settings


def test_health_endpoint_returns_system_status(monkeypatch):
    monkeypatch.setenv("CITYMOT_APP_NAME", "Configured City MOT")
    client, settings = build_client()

    response = client.get(f"{settings.api_prefix}/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "citymot-api",
        "app_name": settings.app_name,
    }


def test_meta_endpoint_returns_current_phase_navigation():
    client, settings = build_client()

    response = client.get(f"{settings.api_prefix}/meta")

    assert response.status_code == 200
    assert response.json() == {
        "app_name": settings.app_name,
        "api_prefix": settings.api_prefix,
        "phase": "phase-5-edge-simulator-result-ingestion",
        "sections": [
            "overview",
            "realtime",
            "history",
            "algorithm-lab",
            "devices",
            "system",
        ],
        "tracking_baseline": {
            "detector": "yolov8m_pretrain_crowdhuman",
            "reid": "osnet_x0_25_msmt17",
            "tracker": "bytetrack",
            "tracker_config": "boxmot/configs/trackers/bytetrack_dual_tuned.yaml",
        },
        "demo_dataset": {
            "dataset": "user_provided_multi_camera",
            "mode": "simulated_edge",
            "channel_count": 16,
            "camera_ids": [
                "demo-01",
                "demo-02",
                "demo-03",
                "demo-04",
                "demo-05",
                "demo-06",
                "demo-07",
                "demo-08",
                "demo-09",
                "demo-10",
                "demo-11",
                "demo-12",
                "demo-13",
                "demo-14",
                "demo-15",
                "demo-16",
            ],
            "video_root_policy": "runtime-configured",
        },
    }


def test_runtime_config_endpoint_uses_configured_api_prefix(monkeypatch):
    monkeypatch.setenv("CITYMOT_API_PREFIX", "/api/internal")
    client, settings = build_client()

    response = client.get("/citymot-runtime.json")

    assert response.status_code == 200
    assert response.json() == {
        "app_name": settings.app_name,
        "api_prefix": settings.api_prefix,
        "api_base_url": f"http://testserver{settings.api_prefix}",
    }
