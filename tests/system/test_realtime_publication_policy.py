from datetime import UTC, datetime
from typing import Literal, get_args, get_origin

import pytest
from pydantic import ValidationError

from apps.api.realtime.publication_policy import (
    REALTIME_MEDIA_STATUSES,
    REALTIME_PUBLICATION_POLICIES,
    RealtimeMediaStatus,
    RealtimePublicationPolicy,
    resolve_published_camera_ids,
)
from apps.api.realtime.schemas import (
    RealtimeDashboardSnapshotRead,
    RealtimeMediaDescriptorRead,
)
from apps.api.settings import Settings


def test_realtime_publication_policy_contract_is_shared_across_settings_and_schemas() -> None:
    assert REALTIME_PUBLICATION_POLICIES == ("full_grid", "bounded_grid", "focus_only")
    assert get_origin(RealtimePublicationPolicy) is Literal
    assert get_args(RealtimePublicationPolicy) == REALTIME_PUBLICATION_POLICIES

    settings_annotation = Settings.model_fields["realtime_publication_policy"].annotation
    snapshot_annotation = RealtimeDashboardSnapshotRead.model_fields["publication_policy"].annotation

    assert get_origin(settings_annotation) is Literal
    assert get_args(settings_annotation) == REALTIME_PUBLICATION_POLICIES
    assert get_origin(snapshot_annotation) is Literal
    assert get_args(snapshot_annotation) == REALTIME_PUBLICATION_POLICIES


def test_realtime_media_descriptor_status_contract_is_closed() -> None:
    assert REALTIME_MEDIA_STATUSES == ("ready", "standby", "degraded", "unavailable")
    assert get_origin(RealtimeMediaStatus) is Literal
    assert get_args(RealtimeMediaStatus) == REALTIME_MEDIA_STATUSES

    descriptor = RealtimeMediaDescriptorRead(
        camera_id=7,
        profile="tile",
        playlist_url="/api/v1/realtime/media/cameras/7/tile/index.m3u8?ticket=test",
        expires_at=datetime(2026, 4, 6, 12, 0, tzinfo=UTC),
        latency_class="live-window",
        status="ready",
        latest_segment_end=None,
    )

    assert descriptor.status == "ready"

    with pytest.raises(ValidationError):
        RealtimeMediaDescriptorRead(
            camera_id=7,
            profile="tile",
            playlist_url="/api/v1/realtime/media/cameras/7/tile/index.m3u8?ticket=test",
            expires_at=datetime(2026, 4, 6, 12, 0, tzinfo=UTC),
            latency_class="live-window",
            status="unknown-status",
            latest_segment_end=None,
        )


def test_resolve_published_camera_ids_matches_policy_contract() -> None:
    ordered_camera_ids = [101, 102, 103, 104]

    assert resolve_published_camera_ids(
        ordered_camera_ids=ordered_camera_ids,
        focus_camera_id=102,
        publication_policy="full_grid",
        eager_secondary_limit=1,
    ) == {101, 102, 103, 104}

    assert resolve_published_camera_ids(
        ordered_camera_ids=ordered_camera_ids,
        focus_camera_id=102,
        publication_policy="bounded_grid",
        eager_secondary_limit=2,
    ) == {101, 102, 103}

    assert resolve_published_camera_ids(
        ordered_camera_ids=ordered_camera_ids,
        focus_camera_id=102,
        publication_policy="focus_only",
        eager_secondary_limit=2,
    ) == {102}

    assert resolve_published_camera_ids(
        ordered_camera_ids=ordered_camera_ids,
        focus_camera_id=None,
        publication_policy="bounded_grid",
        eager_secondary_limit=2,
    ) == set()
