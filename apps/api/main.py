from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from apps.api.analysis.runtime import get_analysis_runtime_manager
from apps.api.devices.runtime import get_ingestion_runtime_manager
from apps.api.routes.auth import router as auth_router
from apps.api.routes.devices import router as devices_router
from apps.api.routes.history import router as history_router
from apps.api.routes.recordings import router as recordings_router
from apps.api.routes.realtime import router as realtime_router
from apps.api.routes.results import router as results_router
from apps.api.routes.shell import router as shell_router
from apps.api.routes.system import runtime_router, system_router
from apps.api.settings import get_settings


@asynccontextmanager
async def app_lifespan(_: FastAPI):
    get_ingestion_runtime_manager()
    get_analysis_runtime_manager().start()
    try:
        yield
    finally:
        get_analysis_runtime_manager().stop()
        get_ingestion_runtime_manager().stop_all()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, lifespan=app_lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.ui_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(runtime_router)
    app.include_router(system_router, prefix=settings.api_prefix)
    app.include_router(auth_router, prefix=settings.api_prefix)
    app.include_router(devices_router, prefix=settings.api_prefix)
    app.include_router(recordings_router, prefix=settings.api_prefix)
    app.include_router(results_router, prefix=settings.api_prefix)
    app.include_router(realtime_router, prefix=settings.api_prefix)
    app.include_router(history_router, prefix=settings.api_prefix)
    app.include_router(shell_router, prefix=settings.api_prefix)
    return app


app = create_app()
