from fastapi import APIRouter

from apps.api.settings import get_settings

system_router = APIRouter(tags=["system"])


@system_router.get("/healthz")
def healthz() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "citymot-api",
        "app_name": settings.app_name,
    }


@system_router.get("/meta")
def meta() -> dict[str, str | list[str]]:
    settings = get_settings()
    return {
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
