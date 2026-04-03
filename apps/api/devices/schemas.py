from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

EdgeNodeType = Literal["simulated_edge", "single_machine", "remote_edge"]
SourceType = Literal["file", "simulated_edge", "rtsp"]
SessionStatus = Literal["idle", "starting", "running", "degraded", "stopped", "failed"]
AnalysisState = Literal["ready_with_overlay", "starting_analysis", "video_only_degraded", "stopped"]


class EdgeNodeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    name: str
    node_type: EdgeNodeType
    description: str | None = None


class EdgeNodeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    node_type: EdgeNodeType | None = None
    description: str | None = None


class EdgeNodeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    node_type: EdgeNodeType
    description: str | None = None
    created_at: datetime


class CameraCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    name: str
    edge_node_id: int | None = None
    source_type: SourceType
    source_uri: str
    config: dict[str, object] | None = None


class CameraUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    edge_node_id: int | None = None
    source_type: SourceType | None = None
    source_uri: str | None = None
    config: dict[str, object] | None = None


class CameraRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    edge_node_id: int | None = None
    source_type: SourceType
    source_uri: str
    status: str
    last_error: str | None = None
    config: dict[str, object] | None = None
    created_at: datetime


class StreamSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    status: SessionStatus
    health_state: str
    reconnect_attempts: int
    reconnect_backoff_seconds: int
    normalized_source: dict[str, object]
    last_error: str | None = None
    analysis_state: AnalysisState
    analysis_origin: str | None = None
    active_result_version_id: int | None = None
    active_analysis_job_id: int | None = None
    analysis_failure_stage: str | None = None
    analysis_failure_reason: str | None = None
    started_at: datetime
    last_heartbeat_at: datetime | None = None
    stopped_at: datetime | None = None
