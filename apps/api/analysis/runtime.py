from __future__ import annotations

import logging
import threading

from apps.api.analysis.worker import run_analysis_queue_once
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)
_STOP_JOIN_TIMEOUT_SECONDS = 0.2


class AnalysisRuntimeManager:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lifecycle_lock = threading.Lock()

    def start(self) -> None:
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event = threading.Event()
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(self._stop_event,),
                name="phase8-analysis-runtime",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        with self._lifecycle_lock:
            thread = self._thread
            stop_event = self._stop_event
            stop_event.set()
        if thread is not None:
            thread.join(timeout=_STOP_JOIN_TIMEOUT_SECONDS)
        with self._lifecycle_lock:
            if self._thread is thread:
                if thread is not None and thread.is_alive():
                    LOGGER.warning(
                        "Analysis runtime worker did not stop within %.2f seconds; allowing stale-lease recovery on restart",
                        _STOP_JOIN_TIMEOUT_SECONDS,
                    )
                self._thread = None

    def _run_loop(self, stop_event: threading.Event | None = None) -> None:
        active_stop_event = stop_event or self._stop_event
        interval = max(get_settings().analysis_job_lease_seconds / 3.0, 1.0)
        consecutive_failures = 0
        while not active_stop_event.is_set():
            try:
                processed = run_analysis_queue_once(worker_id="phase8-runtime-worker")
            except Exception:  # pragma: no cover - defensive logging path
                consecutive_failures += 1
                backoff_seconds = min(interval * (2 ** (consecutive_failures - 1)), 30.0)
                LOGGER.exception(
                    "Analysis runtime worker loop crashed; retrying in %.2f seconds",
                    backoff_seconds,
                )
                if active_stop_event.wait(timeout=backoff_seconds):
                    break
                continue
            consecutive_failures = 0
            if processed == 0 and active_stop_event.wait(timeout=interval):
                break

        with self._lifecycle_lock:
            if self._thread is threading.current_thread():
                self._thread = None


_ANALYSIS_RUNTIME_MANAGER = AnalysisRuntimeManager()


def get_analysis_runtime_manager() -> AnalysisRuntimeManager:
    return _ANALYSIS_RUNTIME_MANAGER
