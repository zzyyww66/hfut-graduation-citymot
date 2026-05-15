"""Pydantic schemas for event rules and statistics."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class RegionRuleCreate(BaseModel):
    camera_id: int
    name: str
    rule_type: Literal["region", "line"]
    geometry: dict
    config: dict | None = None


class RegionRuleUpdate(BaseModel):
    name: str | None = None
    status: Literal["active", "disabled"] | None = None
    geometry: dict | None = None
    config: dict | None = None


class RegionRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    name: str
    rule_type: str
    geometry: dict
    status: str
    config: dict | None
    created_at: datetime
    updated_at: datetime


class EventCameraRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str


class TrackEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    analysis_result_version_id: int
    stream_session_id: int
    rule_id: int
    rule_name: str | None = None
    track_id: int
    event_type: str
    occurred_at: datetime
    detail: dict | None
    created_at: datetime


class TrackEventListRead(BaseModel):
    events: list[TrackEventRead]
    total_count: int


class StatisticsSnapshotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    bucket_type: str
    bucket_start: datetime
    bucket_end: datetime
    pedestrian_count: int
    region_entry_count: int
    line_crossing_count: int
    dwell_event_count: int
    total_event_count: int
    avg_dwell_seconds: float | None
    computed_at: datetime


class CameraStatisticsSummaryRead(BaseModel):
    camera_id: int
    start: str
    end: str
    pedestrian_count: int
    region_entry_count: int
    line_crossing_count: int
    dwell_event_count: int
    total_event_count: int
    avg_dwell_seconds: float | None


class RuleEventCountRead(BaseModel):
    rule_id: int
    rule_name: str
    rule_type: str
    camera_id: int
    event_count: int
    region_entry_count: int
    region_exit_count: int
    line_crossing_count: int
    dwell_event_count: int
    unique_track_count: int


class RuleEventCountListRead(BaseModel):
    items: list[RuleEventCountRead]


class TrafficTrendRead(BaseModel):
    camera_id: int
    bucket_type: str
    snapshots: list[StatisticsSnapshotRead]
