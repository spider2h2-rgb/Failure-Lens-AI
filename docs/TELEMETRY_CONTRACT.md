# FailureLens AI Telemetry Data Contract

Canonical schema definition shared by `collector/schema.py`, `monitoring/validation.py`, `preprocessing/pipeline.py`, `ml_engine/`, and `dl_engine/`.

## 1. Envelope & Batch Limits (`VERSION = 1`)

- **Schema version**: `1` (`schema_version = 1`)
- **Batch size**: `MAX_BATCH = 12` samples per HTTP POST
- **Payload size**: `MAX_PAYLOAD = 256000` bytes
- **Required sample keys**:
  `stream_id` (UUID), `sequence` (`1..2^63-1`), `observed_at` (timezone-aware ISO 8601 within `[now - 2 days, now + 90s]`), `schema_version`, `metrics`, `available` (`sorted(metrics)`), `units` (`{k: UNITS[k] for k in metrics}`).

## 2. Canonical Field Names, Units, and Bounds

| Category | Field | Unit | Valid Range |
| --- | --- | --- | --- |
| **CPU** | `cpu_pct` | `%` | `0..100` (finite) |
| **CPU** | `cpu_mhz` | `MHz` | `0..1e19` |
| **CPU** | `cpu_physical_cores`, `cpu_logical_cores` | `count` | `0..1e19` |
| **CPU** | `cpu_cores_pct` | `%` (array `<= 256`) | `0..100` each |
| **Temperature** | `cpu_temp_c`, `hardware_temp_c`, `gpu_temp_c` | `°C` | `-100..250` |
| **Thermal / Fan** | `fan_rpm` | `RPM` | `0..1e19` |
| **Memory** | `ram_total_bytes`, `ram_available_bytes`, `ram_used_bytes` | `B` | `0..1e19` |
| **Memory** | `ram_pct` | `%` | `0..100` |
| **Swap** | `swap_used_bytes`, `swap_total_bytes`, `swap_in_bytes`, `swap_out_bytes` | `B` | `0..1e19` |
| **GPU** | `gpu_pct`, `gpu_fan_pct` | `%` | `0..100` |
| **GPU** | `gpu_vram_used_bytes`, `gpu_vram_free_bytes`, `gpu_vram_total_bytes` | `B` | `0..1e19` |
| **GPU** | `gpu_sample_age_s` | `s` | `0..1e19` |
| **Disk** | `disk_total_bytes`, `disk_used_bytes`, `disk_free_bytes`, `disk_read_bytes`, `disk_write_bytes` | `B` | `0..1e19` |
| **Disk** | `disk_read_bps`, `disk_write_bps` | `B/s` | `0..1e19` |
| **Disk** | `disk_read_iops`, `disk_write_iops` | `ops/s` | `0..1e19` |
| **Disk** | `disk_busy_pct` | `%` | `0..100` |
| **Network** | `net_sent_bytes`, `net_recv_bytes` | `B` | `0..1e19` |
| **Network** | `net_sent_bps`, `net_recv_bps` | `B/s` | `0..1e19` |
| **Network** | `net_errors_in`, `net_errors_out`, `net_dropped_in`, `net_dropped_out` | `count` | `0..1e19` |
| **Collector / Lag** | `sampling_ms`, `collector_cpu_ms` | `ms` | `0..1e19` |
| **Collector / Lag** | `collector_rss_bytes` | `B` | `0..1e19` |
| **Collector / Lag** | `buffer_drops`, `process_count`, `inet_connections` | `count` | `0..1e19` |
| **System** | `battery_pct` | `%` | `0..100` |
| **System** | `uptime_s` | `s` | `0..1e19` |
| **System** | `system_error_events`, `application_error_events` | `count` | `0..1e19` |

## 3. Missing-Value Behavior (Strict Rule)

1. **Never coerce missing sensors to zero.** If a hardware sensor (such as `cpu_temp_c`, `gpu_temp_c`, `hardware_temp_c`, or `swap_used_bytes` when PDH counters are disabled) cannot be read, `collector/sampler.py` MUST omit the key (`None` filtered before transmission).
2. **Backend validation & storage**: `TelemetryReading.metrics` stores only keys actually present in `available`; omitted sensors are NOT backfilled with `0`.
3. **Preprocessing**: `preprocessing/pipeline.py` emits an explicit `fl_missing_<metric>` boolean flag whenever a value is missing or physically out of range, and never zero-fills missing sensors.
4. **Dashboard rendering**: `templates/dashboard/system_health.html`, `templates/monitoring/live.html`, and `frontend/data.js` render `"Unavailable"` when a sensor key is missing.
5. **Regression lock**: Every PR must pass `tests/test_golden_pipeline.py` against `tests/fixtures/golden_readings.json` (`normal_reading`, `high_load_reading`, and `missing_temperature`).
