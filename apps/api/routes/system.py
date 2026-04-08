from fastapi import APIRouter, Depends, HTTPException, Request, status

from apps.api.auth.dependencies import get_current_user
from apps.api.auth.service import collect_permissions
from apps.api.db.models import User
from apps.api.platform_contract import build_phase_one_contract
from apps.api.results.dataset_health import build_demo_dataset_health
from apps.api.results.package import ReplayDatasetManifestError
from apps.api.settings import get_settings

system_router = APIRouter(tags=["system"])
runtime_router = APIRouter(tags=["system"])
_RUNTIME_DEMO_DATASET_PERMISSION_SLUGS = frozenset({"devices:view", "realtime:view"})


def require_runtime_demo_dataset_access(user: User = Depends(get_current_user)) -> User:
    """Allow diagnostics access to operators who can view devices or realtime state."""

    permissions = set(collect_permissions(user))
    if permissions.isdisjoint(_RUNTIME_DEMO_DATASET_PERMISSION_SLUGS):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return user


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
        "phase": "phase-6-realtime-monitoring-dashboard",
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


@system_router.get("/system/runtime/demo-dataset")
def runtime_demo_dataset(
    _: User = Depends(require_runtime_demo_dataset_access),
) -> dict[str, object]:
    """Return manifest-backed diagnostics for the active replay dataset."""

    settings = get_settings()
    try:
        return build_demo_dataset_health(settings.result_manifest_path)
    except ReplayDatasetManifestError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
