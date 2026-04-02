from __future__ import annotations

import logging
import threading
from time import sleep

from apps.api.analysis.worker import run_analysis_queue_once
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)


class AnalysisRuntimeManager:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="phase8-analysis-runtime", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _run_loop(self) -> None:
        interval = max(get_settings().analysis_job_lease_seconds / 3.0, 1.0)
        consecutive_failures = 0
        while not self._stop_event.is_set():
            try:
                processed = run_analysis_queue_once(worker_id="phase8-runtime-worker")
            except Exception:  # pragma: no cover - defensive logging path
                consecutive_failures += 1
                backoff_seconds = min(interval * (2 ** (consecutive_failures - 1)), 30.0)
                LOGGER.exception(
                    "Analysis runtime worker loop crashed; retrying in %.2f seconds",
                    backoff_seconds,
                )
                sleep(backoff_seconds)
                continue
            consecutive_failures = 0
            if processed == 0:
                sleep(interval)


_ANALYSIS_RUNTIME_MANAGER = AnalysisRuntimeManager()


def get_analysis_runtime_manager() -> AnalysisRuntimeManager:
    return _ANALYSIS_RUNTIME_MANAGER
