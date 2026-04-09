from fastapi import APIRouter, Depends

from apps.api.auth.dependencies import require_permission

router = APIRouter(prefix="/shell", tags=["shell"])


@router.get("/system")
def system_shell(_: object = Depends(require_permission("system:view"))) -> dict[str, str]:
    return {"section": "system", "state": "allowed"}


