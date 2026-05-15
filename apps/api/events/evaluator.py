"""Rule evaluation state machine for track event generation."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from apps.api.events.behavior import (
    detect_abnormal_gathering,
    detect_panic_dispersal,
    detect_sudden_running,
    detect_wandering,
)
from apps.api.events.geometry import crossing_direction, point_in_polygon

ENTRY_DEBOUNCE_FRAMES = 2
VELOCITY_HISTORY_SIZE = 30
POSITION_HISTORY_SIZE = 60
BEHAVIOR_RULE_SENTINEL = 0
BEHAVIOR_COOLDOWN_SECONDS = 60.0
GLOBAL_BEHAVIOR_COOLDOWN_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class RegionRuleSnapshot:
    rule_id: int
    rule_type: str  # "region" or "line"
    polygon: list[tuple[float, float]]
    config: dict


DEFAULT_FRAME_WIDTH = 1280.0
DEFAULT_FRAME_HEIGHT = 720.0


@dataclass(slots=True)
class TrackPointData:
    track_id: int
    x: float
    y: float

    @staticmethod
    def from_pixel(
        track_id: int,
        pixel_x: float,
        pixel_y: float,
        frame_width: float = DEFAULT_FRAME_WIDTH,
        frame_height: float = DEFAULT_FRAME_HEIGHT,
    ) -> "TrackPointData":
        return TrackPointData(
            track_id=track_id,
            x=pixel_x / max(frame_width, 1.0),
            y=pixel_y / max(frame_height, 1.0),
        )


@dataclass(slots=True)
class TrackState:
    track_id: int
    last_point: tuple[float, float] | None = None
    inside_regions: dict[int, datetime] = field(default_factory=dict)
    region_frame_count: dict[int, int] = field(default_factory=dict)
    dwell_emitted: set[int] = field(default_factory=set)
    # Behavior analysis state
    velocity_history: list[float] = field(default_factory=list)
    position_history: list[tuple[float, float, float]] = field(default_factory=list)
    wandering_emitted_at: float = 0.0
    sudden_running_emitted_at: float = 0.0


@dataclass(frozen=True, slots=True)
class PendingEvent:
    rule_id: int
    track_id: int
    event_type: str
    occurred_at: datetime
    detail: dict | None = None


class RuleEvaluator:
    """Maintains per-track state machines and evaluates rules against track positions."""

    def __init__(self, rules: list[RegionRuleSnapshot], *, enable_behavior_events: bool = False) -> None:
        self._region_rules: list[RegionRuleSnapshot] = []
        self._line_rules: list[RegionRuleSnapshot] = []
        self._track_states: dict[int, TrackState] = {}
        self._last_panic_emitted_at: float = 0.0
        self._last_gathering_emitted_at: float = 0.0
        self._enable_behavior_events = enable_behavior_events
        self._set_rules(rules)

    def _set_rules(self, rules: list[RegionRuleSnapshot]) -> None:
        self._region_rules = [r for r in rules if r.rule_type == "region"]
        self._line_rules = [r for r in rules if r.rule_type == "line"]

    def update_rules(self, rules: list[RegionRuleSnapshot]) -> None:
        self._set_rules(rules)

    def evaluate_frame(
        self,
        track_points: list[TrackPointData],
        frame_timestamp: datetime,
    ) -> list[PendingEvent]:
        events: list[PendingEvent] = []
        ts_seconds = frame_timestamp.timestamp()
        current_positions: dict[int, tuple[float, float]] = {}
        current_velocity_vectors: dict[int, tuple[float, float]] = {}

        for tp in track_points:
            state = self._track_states.get(tp.track_id)
            if state is None:
                state = TrackState(track_id=tp.track_id)
                self._track_states[tp.track_id] = state

            current_point = (tp.x, tp.y)

            # Region and line rule evaluation
            events.extend(self._evaluate_region_rules(state, current_point, frame_timestamp))
            events.extend(self._evaluate_line_rules(state, current_point, frame_timestamp))

            # Compute velocity and update history
            if state.last_point is not None and state.position_history:
                prev_ts = state.position_history[-1][2]
                dt = ts_seconds - prev_ts
                if dt > 0:
                    vx = (tp.x - state.last_point[0]) / dt
                    vy = (tp.y - state.last_point[1]) / dt
                    speed = math.sqrt(vx * vx + vy * vy)
                    state.velocity_history.append(speed)
                    if len(state.velocity_history) > VELOCITY_HISTORY_SIZE:
                        state.velocity_history = state.velocity_history[-VELOCITY_HISTORY_SIZE:]
                    current_velocity_vectors[tp.track_id] = (vx, vy)

            state.position_history.append((tp.x, tp.y, ts_seconds))
            if len(state.position_history) > POSITION_HISTORY_SIZE:
                state.position_history = state.position_history[-POSITION_HISTORY_SIZE:]

            current_positions[tp.track_id] = (tp.x, tp.y)

            if self._enable_behavior_events:
                events.extend(self._evaluate_per_track_behaviors(state, frame_timestamp))

            state.last_point = current_point

        if self._enable_behavior_events:
            events.extend(self._evaluate_global_behaviors(
                current_positions, current_velocity_vectors, frame_timestamp,
            ))

        return events

    def _evaluate_per_track_behaviors(
        self,
        state: TrackState,
        timestamp: datetime,
    ) -> list[PendingEvent]:
        events: list[PendingEvent] = []
        ts_sec = timestamp.timestamp()

        # Wandering detection (with cooldown)
        if (ts_sec - state.wandering_emitted_at > BEHAVIOR_COOLDOWN_SECONDS
                and detect_wandering(state.position_history)):
            state.wandering_emitted_at = ts_sec
            events.append(PendingEvent(
                rule_id=BEHAVIOR_RULE_SENTINEL,
                track_id=state.track_id,
                event_type="wandering",
                occurred_at=timestamp,
                detail={"samples": len(state.position_history)},
            ))

        # Sudden running detection (with cooldown)
        if (ts_sec - state.sudden_running_emitted_at > BEHAVIOR_COOLDOWN_SECONDS
                and detect_sudden_running(state.velocity_history)):
            state.sudden_running_emitted_at = ts_sec
            current_speed = state.velocity_history[-1] if state.velocity_history else 0
            events.append(PendingEvent(
                rule_id=BEHAVIOR_RULE_SENTINEL,
                track_id=state.track_id,
                event_type="sudden_running",
                occurred_at=timestamp,
                detail={"velocity": round(current_speed, 4)},
            ))

        return events

    def _evaluate_global_behaviors(
        self,
        current_positions: dict[int, tuple[float, float]],
        current_velocity_vectors: dict[int, tuple[float, float]],
        timestamp: datetime,
    ) -> list[PendingEvent]:
        events: list[PendingEvent] = []
        ts_seconds = timestamp.timestamp()

        # Panic dispersal — cooldown
        # Build per-track baseline average speeds from history
        if ts_seconds - self._last_panic_emitted_at > GLOBAL_BEHAVIOR_COOLDOWN_SECONDS:
            previous_avg_speeds: dict[int, float] = {}
            for tid in current_velocity_vectors:
                state = self._track_states.get(tid)
                if state and len(state.velocity_history) > 5:
                    baseline = state.velocity_history[:-3]
                    if baseline:
                        previous_avg_speeds[tid] = sum(baseline) / len(baseline)
            if detect_panic_dispersal(current_velocity_vectors, previous_avg_speeds):
                self._last_panic_emitted_at = ts_seconds
                first_track = next(iter(current_velocity_vectors), 0)
                accel_count = sum(
                    1 for tid, (vx, vy) in current_velocity_vectors.items()
                    if previous_avg_speeds.get(tid, 0) > 0.01
                    and math.sqrt(vx*vx + vy*vy) >= previous_avg_speeds[tid] * 3.0
                )
                events.append(PendingEvent(
                    rule_id=BEHAVIOR_RULE_SENTINEL,
                    track_id=first_track,
                    event_type="panic_dispersal",
                    occurred_at=timestamp,
                    detail={"accelerating_track_count": accel_count},
                ))

        # Abnormal gathering — cooldown
        if ts_seconds - self._last_gathering_emitted_at > GLOBAL_BEHAVIOR_COOLDOWN_SECONDS:
            positions_list = list(current_positions.values())
            if detect_abnormal_gathering(positions_list):
                self._last_gathering_emitted_at = ts_seconds
                first_track = next(iter(current_positions), 0)
                events.append(PendingEvent(
                    rule_id=BEHAVIOR_RULE_SENTINEL,
                    track_id=first_track,
                    event_type="abnormal_gathering",
                    occurred_at=timestamp,
                    detail={"track_count": len(positions_list)},
                ))

        return events

    def _evaluate_region_rules(
        self,
        state: TrackState,
        current_point: tuple[float, float],
        timestamp: datetime,
    ) -> list[PendingEvent]:
        events: list[PendingEvent] = []

        for rule in self._region_rules:
            rid = rule.rule_id
            inside = point_in_polygon(current_point, rule.polygon)

            if inside:
                if rid not in state.inside_regions:
                    state.region_frame_count[rid] = state.region_frame_count.get(rid, 0) + 1
                    if state.region_frame_count[rid] >= ENTRY_DEBOUNCE_FRAMES:
                        state.inside_regions[rid] = timestamp
                        state.region_frame_count.pop(rid, None)
                        events.append(PendingEvent(
                            rule_id=rid,
                            track_id=state.track_id,
                            event_type="region_entry",
                            occurred_at=timestamp,
                        ))
                else:
                    entry_time = state.inside_regions[rid]
                    dwell_threshold = float(rule.config.get("dwell_threshold_seconds", 0)) if rule.config else 0
                    if dwell_threshold > 0 and rid not in state.dwell_emitted:
                        elapsed = (timestamp - entry_time).total_seconds()
                        if elapsed >= dwell_threshold:
                            state.dwell_emitted.add(rid)
                            events.append(PendingEvent(
                                rule_id=rid,
                                track_id=state.track_id,
                                event_type="dwell",
                                occurred_at=timestamp,
                                detail={"dwell_seconds": round(elapsed, 1)},
                            ))
            else:
                if rid in state.inside_regions:
                    entry_time = state.inside_regions.pop(rid)
                    state.dwell_emitted.discard(rid)
                    state.region_frame_count.pop(rid, None)
                    elapsed = (timestamp - entry_time).total_seconds()
                    events.append(PendingEvent(
                        rule_id=rid,
                        track_id=state.track_id,
                        event_type="region_exit",
                        occurred_at=timestamp,
                        detail={"duration_seconds": round(elapsed, 1)},
                    ))
                else:
                    state.region_frame_count.pop(rid, None)

        return events

    def _evaluate_line_rules(
        self,
        state: TrackState,
        current_point: tuple[float, float],
        timestamp: datetime,
    ) -> list[PendingEvent]:
        if state.last_point is None:
            return []

        events: list[PendingEvent] = []
        for rule in self._line_rules:
            points = rule.polygon
            if len(points) < 2:
                continue
            line_start = tuple(points[0])
            line_end = tuple(points[1])

            direction = crossing_direction(state.last_point, current_point, line_start, line_end)
            if direction is None:
                continue

            direction_filter = rule.config.get("direction") if rule.config else None
            if direction_filter and direction_filter != "any" and direction != direction_filter:
                continue

            events.append(PendingEvent(
                rule_id=rule.rule_id,
                track_id=state.track_id,
                event_type="line_crossing",
                occurred_at=timestamp,
                detail={"direction": direction},
            ))

        return events


__all__ = [
    "BEHAVIOR_RULE_SENTINEL",
    "ENTRY_DEBOUNCE_FRAMES",
    "PendingEvent",
    "RegionRuleSnapshot",
    "RuleEvaluator",
    "TrackPointData",
    "TrackState",
]
