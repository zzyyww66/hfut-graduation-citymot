import logging
import threading
from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from apps.api.bootstrap.camera_resolutions import preload_camera_frame_dimensions
from apps.api.bootstrap.hls_preheat import preheat_demo_primary_hls
from apps.api.db.session import SessionLocal
from apps.api.analysis.runtime import get_analysis_runtime_manager
from apps.api.devices.runtime import get_ingestion_runtime_manager
from apps.api.devices.session_service import recover_interrupted_stream_sessions
from apps.api.realtime.event_state_reconciler import get_event_state_reconciler
from apps.api.recordings.post_processor import get_recording_post_processor
from apps.api.routes.auth import router as auth_router
from apps.api.routes.devices import router as devices_router
from apps.api.routes.events import router as events_router
from apps.api.routes.history import router as history_router
from apps.api.routes.recordings import router as recordings_router
from apps.api.routes.realtime import router as realtime_router
from apps.api.routes.results import router as results_router
from apps.api.routes.shell import router as shell_router
from apps.api.routes.system import runtime_router, system_router
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)



ANYIO_WORKER_THREAD_LIMIT = 128


def _launch_hls_preheat() -> None:
    """Start a detached daemon that pre-generates demo HLS segments.

    Runs outside the lifespan await path so FastAPI can begin serving requests
    immediately. ffmpeg concurrency is capped inside the preheat helper; the
    request-path fallback (A6 ``run_bounded``) still handles any camera that
    the preheat thread hasn't finished yet.
    """

    settings = get_settings()
    if not settings.hls_preheat_enabled:
        LOGGER.info("HLS preheat disabled via CITYMOT_HLS_PREHEAT_ENABLED=false")
        return

    def _target() -> None:
        try:
            # Populate cameras.frame_width/height so request-path overlays
            # never need to shell out to ffprobe. Runs before HLS preheat
            # because the dimensions feed overlay rendering that piggybacks
            # on the same daemon.
            preload_camera_frame_dimensions()
        except Exception:
            LOGGER.exception("camera frame dimension preload terminated unexpectedly")
        try:
            preheat_demo_primary_hls(concurrency=settings.hls_preheat_concurrency)
        except Exception:
            LOGGER.exception("HLS preheat daemon terminated unexpectedly")

    thread = threading.Thread(
        target=_target,
        name="citymot-hls-preheat",
        daemon=True,
    )
    thread.start()


@asynccontextmanager
async def app_lifespan(_: FastAPI):
    # Starlette schedules sync request handlers, Depends(get_db) generators,
    # FileResponse reads and asyncio.to_thread calls on anyio's default
    # worker threadpool (40 slots). With 14 demo cameras streaming HLS +
    # dashboard writes + reconciler + heartbeat persistence, 40 is not
    # enough to avoid starving some routes; bump it to 128 during lifespan.
    anyio.to_thread.current_default_thread_limiter().total_tokens = ANYIO_WORKER_THREAD_LIMIT
    get_ingestion_runtime_manager()
    try:
        with SessionLocal() as session:
            recover_interrupted_stream_sessions(session)
    except Exception:
        LOGGER.exception("Failed to recover interrupted stream sessions at startup")
    get_analysis_runtime_manager().start()
    reconciler = get_event_state_reconciler()
    reconciler.start()
    settings = get_settings()
    post_processor = None
    if settings.recording_post_processor_enabled:
        post_processor = get_recording_post_processor()
        post_processor.start()
    _launch_hls_preheat()
    try:
        yield
    finally:
        if post_processor is not None:
            post_processor.stop(timeout=5.0)
        reconciler.stop(timeout=5.0)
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
    app.include_router(events_router, prefix=settings.api_prefix)
    app.include_router(shell_router, prefix=settings.api_prefix)
    return app


app = create_app()
