"""Event rules and statistics subsystem for Phase 9."""

TRACK_EVENT_TYPES = (
    "region_entry", "region_exit", "line_crossing", "dwell",
    "wandering", "sudden_running", "panic_dispersal", "abnormal_gathering",
)
BEHAVIOR_EVENT_TYPES = ("wandering", "sudden_running", "panic_dispersal", "abnormal_gathering")
OPERATIONAL_EVENT_TYPES = ("region_entry", "region_exit", "line_crossing", "dwell")
REGION_RULE_TYPES = ("region", "line")
REGION_RULE_STATUSES = ("active", "disabled")
STATISTICS_BUCKET_TYPES = ("hourly", "daily")
