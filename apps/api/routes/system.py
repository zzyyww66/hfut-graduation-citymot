from fastapi import APIRouter, Request

from apps.api.platform_contract import build_phase_one_contract
from apps.api.settings import get_settings

system_router = APIRouter(tags=["system"])
runtime_router = APIRouter(tags=["system"])


@system_router.get("/healthz")
def healthz() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "citymot-api",
        "app_name": settings.app_name,
    }


@system_router.get("/meta")
def meta() -> dict[str, object]:
    settings = get_settings()
    response: dict[str, object] = {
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
    }
    response.update(build_phase_one_contract())
    return response


@runtime_router.get("/citymot-runtime.json")
def runtime_config(request: Request) -> dict[str, str]:
    settings = get_settings()
    request_origin = str(request.base_url).rstrip("/")

    return {
        "app_name": settings.app_name,
        "api_prefix": settings.api_prefix,
        "api_base_url": f"{request_origin}{settings.api_prefix}",
    }
