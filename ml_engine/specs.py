from copy import deepcopy

TASKS = (
    ("normal_workload", "Current normal workload class"),
    ("cpu_degradation", "Upcoming CPU-related degradation"),
    ("memory_degradation", "Upcoming memory-related degradation"),
    ("disk_degradation", "Upcoming disk-related degradation"),
    ("network_degradation", "Upcoming network-related degradation"),
    ("performance_degradation", "Upcoming performance degradation"),
    ("failure_event", "Upcoming independently recorded failure"),
    ("normal_anomaly", "Temporal anomaly against normal operation"),
)

DEFAULTS = {
    "window": 6, "gap_seconds": 30, "cadence_seconds": 5, "horizon_seconds": 60,
    "timestamp": "observed_at", "timestamp_unit": "iso", "session": "session_id",
    "entity": "device_id", "metrics": [], "label": "", "positive": "1",
    "trees": 80, "depth": 4, "epochs": 6, "hidden": 24,
    "verified": False,
}

MAX_ACTIVE_JOBS = 24
MAX_WINDOWS_PER_SPLIT = 8000
MIN_WINDOWS_PER_SPLIT = 12
FEATURE_SCHEMA = 1


class TrainingError(ValueError):
    pass


def config_for(values):
    return deepcopy(DEFAULTS) | values
