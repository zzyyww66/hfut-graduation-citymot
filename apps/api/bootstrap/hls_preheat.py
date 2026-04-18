"""Startup HLS pre-heating for the fixed 14-camera demo (A5).

Prior to this bootstrap hook, every HLS playlist request for a demo camera
would trigger the first ffmpeg pre-generation run. With 14 cameras racing
the same 40-slot thread pool that also served dashboard GETs, this meant
first-open tiles stayed black for many seconds.

The preheat module enumerates ``FIXED_DEMO_CACHE_CAMERA_IDS``, looks up
each camera's active stream session, and asks
``SourceDirectPrimaryHlsProvider.materialize`` to produce segments ahead of
time. A ``BoundedSemaphore`` caps concurrent ffmpeg pipelines so we don't
stampede the CPU. Failures are logged per camera and never escalated — the
request path keeps its existing on-demand fallback.
"""

from __future__ import annotations

import logging
import threading
from typing import Iterable

from sqlalchemy import select

from apps.api.db.models import Camera, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.realtime.direct_media import SourceDirectPrimaryHlsProvider
from apps.api.settings import FIXED_DEMO_CACHE_CAMERA_IDS, get_settings

LOGGER = logging.getLogger(__name__)

_SUPPORTED_SOURCE_TYPES = frozenset({"file", "simulated_edge"})


def preheat_demo_primary_hls(
    *,
    concurrency: int | None = None,
    provider: SourceDirectPrimaryHlsProvider | None = None,
    camera_slugs: Iterable[str] | None = None,
) -> int:
    """Pre-generate primary HLS segments for every demo camera with an active session.

    Returns the number of cameras successfully preheated. Never raises: each
    camera's failure is swallowed and logged so startup continues even if one
    source is missing. Runs synchronously on the caller's thread; tests and the
    lifespan daemon are responsible for deciding where to run it.
    """

    settings = get_settings()
    concurrency = concurrency or settings.hls_preheat_concurrency
    provider = provider or SourceDirectPrimaryHlsProvider()
    camera_slugs = tuple(camera_slugs) if camera_slugs is not None else FIXED_DEMO_CACHE_CAMERA_IDS
    if not camera_slugs:
        return 0

    semaphore = threading.BoundedSemaphore(max(int(concurrency), 1))
    targets = _resolve_preheat_targets(camera_slugs)
    if not targets:
        LOGGER.info("HLS preheat: no active demo stream sessions to pre-generate")
        return 0

    success_counter: list[int] = [0]
    success_lock = threading.Lock()
    threads: list[threading.Thread] = []

    def _worker(target: "_PreheatTarget") -> None:
        with semaphore:
            if not _run_single(provider, target):
                return
            with success_lock:
                success_counter[0] += 1

    for target in targets:
        thread = threading.Thread(
            target=_worker,
            args=(target,),
            name=f"citymot-hls-preheat-{target.camera_slug}",
            daemon=True,
        )
        threads.append(thread)
        thread.start()

    for thread in threads:
        thread.join()

    LOGGER.info(
        "HLS preheat: pre-generated %d/%d demo camera primary streams",
        success_counter[0],
        len(targets),
    )
    return success_counter[0]


def _run_single(
    provider: SourceDirectPrimaryHlsProvider,
    target: "_PreheatTarget",
) -> bool:
    try:
        with SessionLocal() as session:
            state = provider.materialize(
                session,
                camera_id=target.camera_id,
                camera_slug=target.camera_slug,
                stream_session_id=target.stream_session_id,
                profile="primary",
            )
    except Exception:
        LOGGER.warning(
            "HLS preheat failed for camera %s (session %s)",
            target.camera_slug,
            target.stream_session_id,
            exc_info=True,
        )
        return False

    profile_state = state.profiles.get("primary")
    if profile_state is None or profile_state.status != "ready":
        error = profile_state.error if profile_state is not None else "missing primary profile"
        LOGGER.warning(
            "HLS preheat skipped for camera %s: %s",
            target.camera_slug,
            error,
        )
        return False
    return True


class _PreheatTarget:
    __slots__ = ("camera_id", "camera_slug", "stream_session_id")

    def __init__(self, *, camera_id: int, camera_slug: str, stream_session_id: int) -> None:
        self.camera_id = camera_id
        self.camera_slug = camera_slug
        self.stream_session_id = stream_session_id


def _resolve_preheat_targets(camera_slugs: tuple[str, ...]) -> list[_PreheatTarget]:
    targets: list[_PreheatTarget] = []
    with SessionLocal() as session:
        camera_rows = session.scalars(
            select(Camera).where(Camera.slug.in_(camera_slugs))
        ).all()
        cameras_by_id = {camera.id: camera for camera in camera_rows}
        if not cameras_by_id:
            return []

        active_sessions = session.scalars(
            select(StreamSession)
            .where(StreamSession.camera_id.in_(cameras_by_id.keys()))
            .where(StreamSession.stopped_at.is_(None))
            .order_by(StreamSession.camera_id.asc(), StreamSession.id.desc())
        ).all()

        seen_cameras: set[int] = set()
        for stream_session in active_sessions:
            if stream_session.camera_id in seen_cameras:
                continue
            seen_cameras.add(stream_session.camera_id)
            source_type = str((stream_session.normalized_source or {}).get("source_type", "")).strip()
            if source_type not in _SUPPORTED_SOURCE_TYPES:
                continue
            camera = cameras_by_id.get(stream_session.camera_id)
            if camera is None:
                continue
            targets.append(
                _PreheatTarget(
                    camera_id=camera.id,
                    camera_slug=camera.slug,
                    stream_session_id=stream_session.id,
                )
            )
    return targets


__all__ = ["preheat_demo_primary_hls"]
