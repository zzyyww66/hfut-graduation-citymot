"""Behavior analysis algorithms for intelligent event detection.

Pure computation functions with no database dependencies.
All coordinates are in normalized [0, 1] frame space.

Design principles:
- Use RELATIVE metrics (compared to own history), not absolute thresholds
- Require temporal change (before vs after), not static snapshots
- Account for perspective distortion by comparing a track to itself
"""

from __future__ import annotations

import math


def compute_velocity(
    p1: tuple[float, float, float],
    p2: tuple[float, float, float],
) -> float:
    """Compute speed (normalized units/second) between two timestamped positions."""
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    dt = p2[2] - p1[2]
    if dt <= 0:
        return 0.0
    return math.sqrt(dx * dx + dy * dy) / dt


def detect_wandering(
    position_history: list[tuple[float, float, float]],
    *,
    min_samples: int = 150,
    displacement_ratio_threshold: float = 0.10,
    min_total_path: float = 0.05,
    min_duration_seconds: float = 5.0,
) -> bool:
    """Detect wandering: person moves back and forth — high total path but
    low net displacement over a sustained period (>5 seconds, >150 samples).
    """
    if len(position_history) < min_samples:
        return False

    duration = position_history[-1][2] - position_history[0][2]
    if duration < min_duration_seconds:
        return False

    total_path = 0.0
    for i in range(1, len(position_history)):
        dx = position_history[i][0] - position_history[i - 1][0]
        dy = position_history[i][1] - position_history[i - 1][1]
        total_path += math.sqrt(dx * dx + dy * dy)

    if total_path < min_total_path:
        return False

    net_dx = position_history[-1][0] - position_history[0][0]
    net_dy = position_history[-1][1] - position_history[0][1]
    net_displacement = math.sqrt(net_dx * net_dx + net_dy * net_dy)

    return (net_displacement / total_path) < displacement_ratio_threshold


def detect_sudden_running(
    velocity_history: list[float],
    *,
    min_samples: int = 25,
    speed_ratio_threshold: float = 4.5,
    min_baseline_samples: int = 10,
    min_current_samples: int = 5,
    min_sustained_above: int = 3,
) -> bool:
    """Detect sudden running using RELATIVE speed change.

    Compares the person's recent speed (last 5 samples) against their own
    baseline. Triggers only when:
    1. At least 20 velocity samples accumulated
    2. Baseline is stable (person was walking normally)
    3. Recent speed is >=6x their own baseline
    4. At least 4 of the last 5 samples exceed the threshold (sustained, not a spike)
    """
    if len(velocity_history) < min_samples:
        return False

    baseline = velocity_history[:-min_current_samples]
    recent = velocity_history[-min_current_samples:]

    if len(baseline) < min_baseline_samples:
        return False

    avg_baseline = sum(baseline) / len(baseline)
    avg_recent = sum(recent) / len(recent)

    # Baseline must show actual movement
    if avg_baseline < 0.01:
        return False

    # Baseline must be relatively stable
    variance = sum((v - avg_baseline) ** 2 for v in baseline) / len(baseline)
    std_dev = math.sqrt(variance)
    if std_dev > avg_baseline:
        return False

    # Average recent must exceed threshold
    if avg_recent < avg_baseline * speed_ratio_threshold:
        return False

    # Must be sustained: at least N of last samples above threshold
    threshold = avg_baseline * speed_ratio_threshold
    above_count = sum(1 for v in recent if v >= threshold)
    return above_count >= min_sustained_above


def detect_panic_dispersal(
    current_velocity_vectors: dict[int, tuple[float, float]],
    previous_avg_speeds: dict[int, float],
    *,
    min_tracks: int = 10,
    min_accelerating_tracks: int = 6,
    speed_increase_ratio: float = 4.0,
    direction_divergence_threshold: float = 1.0,  # ~57 degrees
) -> bool:
    """Detect panic dispersal: multiple people who were walking normally
    SUDDENLY accelerate AND scatter in divergent directions.

    Key difference from previous version:
    - Requires comparing current speed to each track's own previous average
    - Multiple tracks must SIMULTANEOUSLY show sudden acceleration
    - Those accelerating tracks must also be moving in divergent directions
    - This prevents false positives from normal crowds walking in different directions
    """
    if len(current_velocity_vectors) < min_tracks:
        return False

    # Find tracks that are currently accelerating relative to their own baseline
    accelerating_tracks: dict[int, tuple[float, float]] = {}
    for tid, (vx, vy) in current_velocity_vectors.items():
        current_speed = math.sqrt(vx * vx + vy * vy)
        prev_avg = previous_avg_speeds.get(tid, 0)
        if prev_avg < 0.01:
            continue
        if current_speed >= prev_avg * speed_increase_ratio:
            accelerating_tracks[tid] = (vx, vy)

    if len(accelerating_tracks) < min_accelerating_tracks:
        return False

    # Check direction divergence among the accelerating tracks
    angles = [math.atan2(v[1], v[0]) for v in accelerating_tracks.values()]
    if len(angles) < 2:
        return False

    angle_diffs: list[float] = []
    for i in range(len(angles)):
        for j in range(i + 1, len(angles)):
            diff = abs(angles[i] - angles[j])
            if diff > math.pi:
                diff = 2 * math.pi - diff
            angle_diffs.append(diff)

    mean_angle_diff = sum(angle_diffs) / len(angle_diffs) if angle_diffs else 0
    return mean_angle_diff > direction_divergence_threshold


def detect_abnormal_gathering(
    positions: list[tuple[float, float]],
    *,
    min_tracks: int = 8,
    radius_threshold: float = 0.08,
) -> bool:
    """Detect abnormal gathering: many tracks clustered within a small
    radius around their centroid.
    """
    if len(positions) < min_tracks:
        return False

    cx = sum(p[0] for p in positions) / len(positions)
    cy = sum(p[1] for p in positions) / len(positions)

    nearby = sum(
        1
        for p in positions
        if math.sqrt((p[0] - cx) ** 2 + (p[1] - cy) ** 2) < radius_threshold
    )
    return nearby >= min_tracks


__all__ = [
    "compute_velocity",
    "detect_abnormal_gathering",
    "detect_panic_dispersal",
    "detect_sudden_running",
    "detect_wandering",
]
