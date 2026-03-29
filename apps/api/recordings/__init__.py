RECORDING_SEGMENT_STATUSES = ("writing", "finalized", "partial", "failed", "expired")
RECORDING_INTEGRITY_FLAGS = ("ok", "truncated", "missing_file", "corrupt")
RECORDING_HEALTH_STATES = ("idle", "recording", "degraded", "stale")
DEFAULT_RECORDING_CONTAINER = "jpeg_sequence"
DEFAULT_RECORDING_CODEC = "jpeg"

__all__ = [
    "DEFAULT_RECORDING_CODEC",
    "DEFAULT_RECORDING_CONTAINER",
    "RECORDING_HEALTH_STATES",
    "RECORDING_INTEGRITY_FLAGS",
    "RECORDING_SEGMENT_STATUSES",
]
