from datetime import timedelta

from django.utils import timezone

from collector.schema import METRICS

RANGES = {"15m": 900, "1h": 3600, "6h": 21600, "24h": 86400, "7d": 604800}
GROUPS = {
    "monitoring": ("cpu_pct", "ram_pct", "gpu_pct"),
    "system-health": ("cpu_temp_c", "hardware_temp_c", "fan_rpm", "battery_pct", "uptime_s"),
    "cpu": ("cpu_pct", "cpu_mhz", "cpu_temp_c", "cpu_physical_cores", "cpu_logical_cores"),
    "memory": ("ram_pct", "ram_total_bytes", "ram_used_bytes", "ram_available_bytes", "swap_used_bytes", "swap_total_bytes"),
    "gpu": ("gpu_pct", "gpu_vram_used_bytes", "gpu_vram_free_bytes", "gpu_vram_total_bytes", "gpu_temp_c", "gpu_fan_pct", "gpu_sample_age_s"),
    "disk": ("disk_read_bps", "disk_write_bps", "disk_busy_pct", "disk_total_bytes", "disk_used_bytes", "disk_free_bytes", "disk_read_iops", "disk_write_iops"),
    "network": ("net_recv_bps", "net_sent_bps", "net_errors_in", "net_errors_out", "inet_connections"),
    "processes": ("process_count", "process_top10_ram_pct", "collector_cpu_ms"),
}
DISPLAY = {
    "cpu_pct": "CPU utilization", "ram_pct": "RAM utilization", "gpu_pct": "GPU utilization",
    "gpu_vram_used_bytes": "VRAM used", "cpu_temp_c": "CPU temperature",
    "gpu_temp_c": "GPU temperature",
    "disk_read_bps": "Disk read activity", "disk_write_bps": "Disk write activity",
    "net_recv_bps": "Network receive rate", "net_sent_bps": "Network send rate",
    "collector_cpu_ms": "Collector CPU time", "collector_rss_bytes": "Collector working set",
    "sampling_ms": "Sample collection duration",
}
MAX_EXPORT = 50_000


def label(metric):
    return DISPLAY.get(metric, metric.replace("_", " ").capitalize())


def requested_range(request):
    requested = request.GET.get("range", "1h")
    return requested if requested in RANGES else "1h"


def series(device, range_name, metric, *, bucket_count=240):
    seconds = RANGES[range_name]
    end = timezone.now()
    start = end - timedelta(seconds=seconds)
    bin_seconds = max(1, seconds / bucket_count)
    buckets = {}
    queryset = device.readings.filter(observed_at__gte=start, observed_at__lte=end)
    for observed, metrics in queryset.order_by("observed_at", "pk").values_list("observed_at", "metrics").iterator(chunk_size=800):
        bin_number = int((observed - start).total_seconds() / bin_seconds)
        if metric in metrics:
            total, count = buckets.get(bin_number, (0, 0))
            buckets[bin_number] = total + metrics[metric], count + 1
    return {
        "kind": "time", "axis": "time", "name": label(metric), "unit": METRICS[metric],
        "points": [
            [(start + timedelta(seconds=number * bin_seconds)).isoformat(),
             round(buckets[number][0] / buckets[number][1], 3) if number in buckets else None]
            for number in range(bucket_count + 1)
        ],
    }
