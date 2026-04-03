from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from apps.api.history.schemas import validate_history_window


class AnalysisResultVersionSummaryRead(BaseModel):
    id: int
    slug: str
    source_type: str
    display_name: str


class AnalysisJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_camera_id: int
    camera_ids: list[int] = Field(min_length=1)
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    base_result_version_id: int | None = None
    requested_note: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_window(self) -> "AnalysisJobCreate":
        self.window_start, self.window_end = validate_history_window(
            self.window_start,
            self.window_end,
            start_label="window_start",
            end_label="window_end",
        )
        if self.primary_camera_id not in self.camera_ids:
            raise ValueError("primary_camera_id must be included in camera_ids")
        if not self.window_start <= self.anchor_at < self.window_end:
            raise ValueError("anchor_at must fall within [window_start, window_end)")
        return self


class AnalysisJobRunRead(BaseModel):
    id: int
    attempt_number: int
    worker_id: str
    status: Literal["processing", "succeeded", "failed"]
    heartbeat_at: datetime | None
    failure_reason: str | None
    failure_stage: str | None
    started_at: datetime | None
    finished_at: datetime | None


class AnalysisJobRead(BaseModel):
    id: int
    job_type: Literal["offline_reanalysis", "auto_startup"]
    status: Literal["queued", "processing", "succeeded", "failed"]
    primary_camera_id: int
    camera_ids: list[int]
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    progress_percent: int
    failure_reason: str | None
    failure_stage: str | None
    requested_note: str | None
    base_result_version_id: int | None
    target_result_version: AnalysisResultVersionSummaryRead
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    runs: list[AnalysisJobRunRead]
