INGEST_BATCH_STATUSES = ("accepted", "duplicate_ignored", "conflict", "failed")
RESULT_ALIGNMENT_STATUSES = ("aligned", "unaligned")
RESULT_REPLAY_STATES = ("idle", "running", "degraded", "completed")
RESULT_SOURCE_TYPES = ("realtime", "offline_reanalysis")

DEFAULT_RESULT_REPLAY_BATCH_SIZE = 12
DEFAULT_RESULT_REPLAY_TICK_SECONDS = 0.25

__all__ = [
    "DEFAULT_RESULT_REPLAY_BATCH_SIZE",
    "DEFAULT_RESULT_REPLAY_TICK_SECONDS",
    "INGEST_BATCH_STATUSES",
    "RESULT_ALIGNMENT_STATUSES",
    "RESULT_REPLAY_STATES",
    "RESULT_SOURCE_TYPES",
]
