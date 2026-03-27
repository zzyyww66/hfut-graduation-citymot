from fastapi.testclient import TestClient

from apps.api.main import app
from apps.api.settings import get_settings


def test_health_endpoint_returns_system_status():
    settings = get_settings()
    client = TestClient(app)

    response = client.get(f"{settings.api_prefix}/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "citymot-api",
        "app_name": settings.app_name,
    }


def test_meta_endpoint_returns_phase_one_navigation():
    settings = get_settings()
    client = TestClient(app)

    response = client.get(f"{settings.api_prefix}/meta")

    assert response.status_code == 200
    assert response.json() == {
        "app_name": settings.app_name,
        "api_prefix": settings.api_prefix,
        "phase": "phase-1-foundation",
        "sections": [
            "overview",
            "realtime",
            "history",
            "algorithm-lab",
            "devices",
            "system",
        ],
    }
