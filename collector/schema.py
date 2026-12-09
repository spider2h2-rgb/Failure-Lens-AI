"""Versioned names and canonical units shared by the collector and server."""

from math import isfinite

VERSION = 1
MAX_BATCH = 12
MAX_PAYLOAD = 256_000
METRICS = {
    "cpu_pct": "%", "cpu_mhz": "MHz", "cpu_physical_cores": "count", "cpu_logical_cores": "count",
    "cpu_temp_c": "°C", "hardware_temp_c": "°C", "fan_rpm": "RPM",
    "ram_total_bytes": "B", "ram_available_bytes": "B", "ram_used_bytes": "B", "ram_pct": "%",
    "swap_used_bytes": "B", "swap_total_bytes": "B", "swap_in_bytes": "B", "swap_out_bytes": "B",
    "gpu_pct": "%", "gpu_temp_c": "°C", "gpu_vram_used_bytes": "B",
    "gpu_vram_free_bytes": "B", "gpu_vram_total_bytes": "B", "gpu_fan_pct": "%", "gpu_sample_age_s": "s",
    "disk_total_bytes": "B", "disk_used_bytes": "B", "disk_free_bytes": "B",
    "disk_read_bytes": "B", "disk_write_bytes": "B", "disk_read_bps": "B/s", "disk_write_bps": "B/s",
    "disk_read_iops": "ops/s", "disk_write_iops": "ops/s", "disk_busy_pct": "%",
    "net_sent_bytes": "B", "net_recv_bytes": "B", "net_sent_bps": "B/s", "net_recv_bps": "B/s",
    "net_errors_in": "count", "net_errors_out": "count", "net_dropped_in": "count", "net_dropped_out": "count",
    "inet_connections": "count", "process_count": "count", "process_top10_ram_pct": "%",
    "battery_pct": "%", "uptime_s": "s", "system_error_events": "count", "application_error_events": "count",
    "collector_cpu_ms": "ms", "collector_rss_bytes": "B", "sampling_ms": "ms", "buffer_drops": "count",
}
ARRAYS = {"cpu_cores_pct": "%", "processes": "mixed", "gpus": "mixed"}
UNITS = METRICS | ARRAYS
GPU_FIELDS = {
    "index", "name", "gpu_pct", "gpu_temp_c", "gpu_vram_used_bytes",
    "gpu_vram_free_bytes", "gpu_vram_total_bytes", "gpu_fan_pct",
}
PROCESS_FIELDS = {"pid", "name", "cpu_pct", "ram_bytes", "created_at", "status", "gpu_vram_bytes"}


def valid_number(value, lower=0, upper=1e19):
    return type(value) in (int, float) and lower <= value <= upper and isfinite(value)


def valid_metric(name, value):
    unit = METRICS[name]
    if unit == "%":
        return valid_number(value, 0, 100)
    if unit == "°C":
        return valid_number(value, -100, 250)
    return valid_number(value)
