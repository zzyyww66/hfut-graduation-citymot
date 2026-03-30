from datetime import UTC, datetime, timedelta

from apps.api.realtime.focus import FocusCandidate, FocusPolicy, resolve_focus_transition


def test_focus_policy_honors_manual_lock_and_cooldown() -> None:
    current_time = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
    policy = FocusPolicy(minimum_dwell_seconds=8, manual_cooldown_seconds=10)
    current = FocusCandidate(camera_id=1, priority=50, reason="operator")
    incoming = FocusCandidate(camera_id=2, priority=90, reason="event:alignment_warning")

    result = resolve_focus_transition(
        policy=policy,
        mode="manual_locked",
        current=current,
        incoming=incoming,
        manual_camera_id=1,
        last_switched_at=current_time - timedelta(seconds=2),
        last_manual_at=current_time - timedelta(seconds=2),
        auto_follow_enabled=False,
        now=current_time,
    )

    assert result.camera_id == 1
    assert result.return_camera_id == 1
    assert result.cooldown_active is True
    assert result.last_switch_reason == "manual_lock_preserved"


def test_focus_policy_rejects_same_priority_thrash() -> None:
    current_time = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
    policy = FocusPolicy(minimum_dwell_seconds=8, manual_cooldown_seconds=10)
    current = FocusCandidate(camera_id=1, priority=90, reason="steady_state")
    incoming = FocusCandidate(camera_id=2, priority=90, reason="event:same_priority_warning")

    result = resolve_focus_transition(
        policy=policy,
        mode="auto_follow",
        current=current,
        incoming=incoming,
        manual_camera_id=None,
        last_switched_at=current_time - timedelta(seconds=20),
        last_manual_at=None,
        auto_follow_enabled=True,
        now=current_time,
    )

    assert result.camera_id == 1
    assert result.last_switch_reason == "steady_state"
    assert result.cooldown_active is False


def test_focus_policy_promotes_higher_priority_event_after_dwell_and_keeps_return_target() -> None:
    current_time = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
    policy = FocusPolicy(minimum_dwell_seconds=8, manual_cooldown_seconds=10)
    current = FocusCandidate(camera_id=1, priority=50, reason="steady_state")
    incoming = FocusCandidate(camera_id=2, priority=90, reason="event:alignment_warning")

    result = resolve_focus_transition(
        policy=policy,
        mode="manual_with_auto_follow",
        current=current,
        incoming=incoming,
        manual_camera_id=1,
        last_switched_at=current_time - timedelta(seconds=12),
        last_manual_at=current_time - timedelta(seconds=12),
        auto_follow_enabled=True,
        now=current_time,
    )

    assert result.camera_id == 2
    assert result.return_camera_id == 1
    assert result.last_switch_reason == "event:alignment_warning"
    assert result.cooldown_active is False
