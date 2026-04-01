HISTORY_EXPORT_KINDS = ("snapshot", "clip")
HISTORY_EXPORT_STATUSES = ("pending", "processing", "ready", "failed")
HISTORY_MEDIA_PROFILES = ("primary", "tile")
HISTORY_CHANNEL_STATES = ("ready", "gap", "no_overlay", "degraded")
HISTORY_OVERLAY_STATES = ("ready", "no_overlay", "unaligned", "degraded")
HISTORY_TIMELINE_ITEM_KINDS = (
    "recording_segment",
    "playback_gap",
    "degraded_segment",
    "result_coverage",
    "result_gap",
)

__all__ = [
    "HISTORY_CHANNEL_STATES",
    "HISTORY_EXPORT_KINDS",
    "HISTORY_EXPORT_STATUSES",
    "HISTORY_MEDIA_PROFILES",
    "HISTORY_OVERLAY_STATES",
    "HISTORY_TIMELINE_ITEM_KINDS",
]
