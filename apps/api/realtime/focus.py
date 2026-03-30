from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class FocusPolicy:
    minimum_dwell_seconds: int
    manual_cooldown_seconds: int


@dataclass(frozen=True)
class FocusCandidate:
    camera_id: int | None
    priority: int
    reason: str


@dataclass(frozen=True)
class FocusTransition:
    camera_id: int | None
    locked_camera_id: int | None
    return_camera_id: int | None
    last_switch_reason: str
    cooldown_active: bool


def resolve_focus_transition(
    *,
    policy: FocusPolicy,
    mode: str,
    current: FocusCandidate,
    incoming: FocusCandidate | None,
    manual_camera_id: int | None,
    last_switched_at: datetime | None,
    last_manual_at: datetime | None,
    auto_follow_enabled: bool,
    now: datetime,
) -> FocusTransition:
    dwell_active = (
        last_switched_at is not None
        and now - last_switched_at < timedelta(seconds=policy.minimum_dwell_seconds)
    )
    manual_cooldown_active = (
        last_manual_at is not None
        and now - last_manual_at < timedelta(seconds=policy.manual_cooldown_seconds)
    )

    def preserve_current(*, reason: str, cooldown_active: bool) -> FocusTransition:
        return FocusTransition(
            camera_id=current.camera_id,
            locked_camera_id=manual_camera_id if mode != "auto_follow" else None,
            return_camera_id=manual_camera_id if mode == "manual_with_auto_follow" else None,
            last_switch_reason=reason,
            cooldown_active=cooldown_active,
        )

    if mode == "manual_locked":
        locked_camera_id = manual_camera_id or current.camera_id
        return FocusTransition(
            camera_id=locked_camera_id,
            locked_camera_id=locked_camera_id,
            return_camera_id=locked_camera_id,
            last_switch_reason="manual_lock_preserved",
            cooldown_active=manual_cooldown_active,
        )

    if incoming is None or not auto_follow_enabled:
        return preserve_current(
            reason=current.reason,
            cooldown_active=manual_cooldown_active,
        )

    if dwell_active or manual_cooldown_active:
        return preserve_current(
            reason=current.reason,
            cooldown_active=True,
        )

    if current.camera_id == incoming.camera_id:
        return FocusTransition(
            camera_id=current.camera_id,
            locked_camera_id=manual_camera_id if mode != "auto_follow" else None,
            return_camera_id=manual_camera_id if mode == "manual_with_auto_follow" else None,
            last_switch_reason=incoming.reason,
            cooldown_active=False,
        )

    if incoming.priority <= current.priority:
        return preserve_current(
            reason=current.reason,
            cooldown_active=False,
        )

    return FocusTransition(
        camera_id=incoming.camera_id,
        locked_camera_id=manual_camera_id if mode != "auto_follow" else None,
        return_camera_id=manual_camera_id if mode == "manual_with_auto_follow" else None,
        last_switch_reason=incoming.reason,
        cooldown_active=False,
    )
