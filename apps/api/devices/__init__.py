"""Phase 3 device-management services."""

SOURCE_TYPES = ("file", "simulated_edge", "rtsp")
EDGE_NODE_TYPES = ("simulated_edge", "single_machine", "remote_edge")
SESSION_STATUSES = ("idle", "starting", "running", "degraded", "stopped", "failed")

__all__ = ["EDGE_NODE_TYPES", "SESSION_STATUSES", "SOURCE_TYPES"]
