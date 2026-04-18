"""Background thread that keeps ``PlatformRuntimeEventState`` in sync.

Prior to A2, every ``GET /dashboard`` request executed INSERT / UPDATE / DELETE
statements on ``platform_runtime_event_states`` inside the request handler, and
``notifier.publish_realtime_dashboard_refreshes`` ran the same path once per
subscribed user on every camera state change.  With 14 cameras that pattern
caused N x users writes per event and made dashboard reads stall behind their
own writes.

The reconciler splits the two responsibilities:

* GET handlers call a pure-read view (``build_platform_runtime_events``) that
  emits events from the current DB state plus transient "pending" entries for
  newly-observed signatures.
* This thread owns every state mutation.  Callers signal it via
  :meth:`PlatformEventStateReconciler.request`; the loop then debounces for
  ``debounce_seconds`` and runs ``reconcile_platform_runtime_events`` against
  the shared engine.  A periodic ``tick_seconds`` wakeup also reconciles so
  orphaned state rows get cleaned up even when no explicit request arrives.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Optional

from apps.api.db.session import SessionLocal

LOGGER = logging.getLogger(__name__)

_ReconcileFn = Callable[[object], None]


class PlatformEventStateReconciler:
    """Daemon-thread driven reconciler for ``PlatformRuntimeEventState``."""

    def __init__(
        self,
        *,
        tick_seconds: float = 5.0,
        debounce_seconds: float = 0.2,
        reconcile_fn: Optional[_ReconcileFn] = None,
    ) -> None:
        self._tick_seconds = max(tick_seconds, 0.5)
        self._debounce_seconds = max(debounce_seconds, 0.0)
        self._wakeup = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._reconcile_fn = reconcile_fn  # resolved lazily on first tick

    # ----- lifecycle ---------------------------------------------------

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._wakeup.clear()
        thread = threading.Thread(
            target=self._loop,
            name="citymot-event-state-reconciler",
            daemon=True,
        )
        self._thread = thread
        thread.start()

    def stop(self, *, timeout: float = 10.0) -> None:
        self._stop_event.set()
        self._wakeup.set()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=timeout)

    # ----- signalling --------------------------------------------------

    def request(self) -> None:
        """Ask the reconciler to run once the debounce window expires."""

        self._wakeup.set()

    # ----- loop --------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            # Wait for either an explicit request or the tick timer.
            triggered = self._wakeup.wait(timeout=self._tick_seconds)
            if self._stop_event.is_set():
                return
            if triggered and self._debounce_seconds > 0:
                # Coalesce further requests that arrive inside the debounce
                # window so we do one DB pass per storm of state changes.
                self._wakeup.clear()
                if self._stop_event.wait(self._debounce_seconds):
                    return
            else:
                self._wakeup.clear()
            try:
                self._run_once()
            except Exception:
                LOGGER.exception("platform event state reconciler failed")

    def _run_once(self) -> None:
        fn = self._reconcile_fn
        if fn is None:
            # Import lazily to avoid circular import at module load.
            from apps.api.realtime.service import reconcile_platform_runtime_events

            fn = reconcile_platform_runtime_events
            self._reconcile_fn = fn
        with SessionLocal() as session:
            fn(session)


_lock = threading.Lock()
_singleton: PlatformEventStateReconciler | None = None


def get_event_state_reconciler() -> PlatformEventStateReconciler:
    global _singleton
    with _lock:
        if _singleton is None:
            _singleton = PlatformEventStateReconciler()
        return _singleton


def reset_event_state_reconciler_for_tests() -> None:
    global _singleton
    with _lock:
        if _singleton is not None:
            _singleton.stop(timeout=2.0)
        _singleton = None


__all__ = [
    "PlatformEventStateReconciler",
    "get_event_state_reconciler",
    "reset_event_state_reconciler_for_tests",
]
