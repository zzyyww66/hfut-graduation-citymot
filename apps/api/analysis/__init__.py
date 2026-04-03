ANALYSIS_JOB_TYPES = ("offline_reanalysis", "auto_startup")
ANALYSIS_JOB_STATUSES = ("queued", "processing", "succeeded", "failed")
ANALYSIS_JOB_RUN_STATUSES = ("processing", "succeeded", "failed")

__all__ = [
    "ANALYSIS_JOB_RUN_STATUSES",
    "ANALYSIS_JOB_STATUSES",
    "ANALYSIS_JOB_TYPES",
]
