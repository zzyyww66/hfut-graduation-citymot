"""Bounded subprocess helper with per-kind concurrency gates and mandatory timeouts.

All ffmpeg / ffprobe / boxmot invocations in the API must go through this module so
that a single runaway subprocess cannot starve the anyio worker threadpool that
Starlette uses to schedule blocking handlers. The concurrency ceiling is applied
across the whole process via threading semaphores; timeouts convert hangs into a
raised exception instead of silently holding a thread.
"""

from __future__ import annotations

import logging
import subprocess
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal, Sequence

LOGGER = logging.getLogger(__name__)

SubprocessKind = Literal["ffmpeg", "ffprobe", "boxmot"]


class SubprocessTimeoutError(RuntimeError):
    """Raised when a bounded subprocess exceeds its configured timeout."""

    def __init__(self, kind: SubprocessKind, timeout: float, cmd: Sequence[str]) -> None:
        self.kind = kind
        self.timeout = timeout
        self.cmd = list(cmd)
        head = " ".join(str(part) for part in self.cmd[:4])
        super().__init__(
            f"subprocess ({kind}) exceeded timeout of {timeout:.1f}s: {head} ..."
        )


@dataclass(frozen=True)
class _KindConfig:
    concurrency: int
    default_timeout: float


def _load_kind_configs() -> dict[SubprocessKind, _KindConfig]:
    from apps.api.settings import get_settings

    settings = get_settings()
    return {
        "ffmpeg": _KindConfig(
            concurrency=getattr(settings, "subprocess_ffmpeg_concurrency", 4),
            default_timeout=float(
                getattr(settings, "subprocess_ffmpeg_timeout_seconds", 60.0)
            ),
        ),
        "ffprobe": _KindConfig(
            concurrency=getattr(settings, "subprocess_ffprobe_concurrency", 8),
            default_timeout=float(
                getattr(settings, "subprocess_ffprobe_timeout_seconds", 10.0)
            ),
        ),
        "boxmot": _KindConfig(
            concurrency=getattr(settings, "subprocess_boxmot_concurrency", 2),
            default_timeout=float(
                getattr(settings, "subprocess_boxmot_timeout_seconds", 900.0)
            ),
        ),
    }


@lru_cache(maxsize=1)
def _kind_state() -> dict[SubprocessKind, tuple[threading.BoundedSemaphore, _KindConfig]]:
    configs = _load_kind_configs()
    return {
        kind: (threading.BoundedSemaphore(cfg.concurrency), cfg)
        for kind, cfg in configs.items()
    }


def run_bounded(
    cmd: Sequence[str],
    *,
    kind: SubprocessKind,
    timeout: float | None = None,
    check: bool = False,
    capture_output: bool = True,
    text: bool = True,
    **kwargs: Any,
) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` under the ``kind`` concurrency gate with a mandatory timeout.

    The gate is a process-wide :class:`threading.BoundedSemaphore`; acquisition
    itself is time-limited to ``timeout + 5s`` so that a fully saturated kind
    cannot wedge the caller indefinitely.
    """

    state = _kind_state()
    try:
        semaphore, cfg = state[kind]
    except KeyError as exc:
        raise ValueError(f"Unknown subprocess kind: {kind!r}") from exc

    effective_timeout = cfg.default_timeout if timeout is None else float(timeout)
    gate_budget = max(effective_timeout, 1.0) + 5.0
    if not semaphore.acquire(timeout=gate_budget):
        raise SubprocessTimeoutError(kind, effective_timeout, cmd)

    try:
        return subprocess.run(
            list(cmd),
            check=check,
            capture_output=capture_output,
            text=text,
            timeout=effective_timeout,
            **kwargs,
        )
    except subprocess.TimeoutExpired as exc:
        LOGGER.warning(
            "subprocess (%s) timed out after %.1fs: %s",
            kind,
            effective_timeout,
            " ".join(str(part) for part in list(cmd)[:6]),
        )
        raise SubprocessTimeoutError(kind, effective_timeout, cmd) from exc
    finally:
        semaphore.release()


def reset_kind_state_for_tests() -> None:
    """Clear the cached semaphore/config state; intended for test fixtures."""

    _kind_state.cache_clear()
