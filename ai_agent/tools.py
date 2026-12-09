from math import isfinite
from statistics import fmean

import numpy as np

CPU = ("cpu_pct", "cpu_mhz")
MEMORY = ("ram_pct", "ram_available_bytes", "swap_used_bytes", "swap_in_bytes", "swap_out_bytes")
GPU = ("gpu_pct", "gpu_vram_used_bytes", "gpu_temp_c")
DISK = ("disk_read_bps", "disk_write_bps", "disk_busy_pct", "disk_free_bytes")
NETWORK = ("net_recv_bps", "net_sent_bps", "net_errors_in", "net_errors_out")
TEMPERATURE = ("cpu_temp_c", "hardware_temp_c", "gpu_temp_c")

REQUIRED_SOURCE = "authorized collector telemetry"
HISTORY_LIMIT = 120


def _numeric(value):
    return type(value) in (float, int) and isfinite(value)


def _clean(text):
    return "".join(character for character in str(text) if character.isprintable())[:100]


class EvidenceTools:
    def __init__(self, investigation):
        self.device = investigation.incident.device
        self.owner = self.device.owner
        self.prediction = investigation.incident.prediction
        self.rows = list(self.device.readings.order_by("-observed_at", "-pk")[:HISTORY_LIMIT])[::-1]
        self.latest = self.rows[-1] if self.rows else None

    def recent(self, names):
        if self.latest is None:
            return {}
        return {
            "measured_at": self.latest.observed_at.isoformat(),
            "metrics": {name: self.latest.metrics[name] for name in names if name in self.latest.metrics},
        }

    def history(self, names):
        findings = {}
        for name in names:
            points = [row.metrics[name] for row in self.rows if _numeric(row.metrics.get(name))]
            if points:
                findings[name] = {
                    "observations": len(points), "first": points[0], "latest": points[-1],
                    "minimum": min(points), "maximum": max(points), "mean": round(fmean(points), 4),
                }
        if not findings:
            return {}
        return {"scope": "recent stored readings", "metrics": findings}

    def process_list(self, metric):
        sample = next((row for row in reversed(self.rows) if "processes" in row.metrics), None)
        if sample is None:
            return {}
        records = [row for row in sample.metrics["processes"] if _numeric(row.get(metric))]
        ranked = sorted(records, key=lambda row: row[metric], reverse=True)[:5]
        return {"measured_at": sample.observed_at.isoformat(), "processes": [
            {"name": _clean(row["name"]), "pid": row["pid"], metric: row[metric]} for row in ranked
        ]}

    def previous(self):
        return {"incidents": list(self.device.incidents.order_by("-opened_at").values(
            "severity", "state", "confirmed_abnormal",
        )[:8])}

    def correlations(self):
        pairs = [("ram_available_bytes", "swap_used_bytes"), ("cpu_pct", "disk_busy_pct"), ("gpu_pct", "gpu_temp_c")]
        findings = []
        for a, b in pairs:
            values = [(row.metrics[a], row.metrics[b]) for row in self.rows if (
                _numeric(row.metrics.get(a)) and _numeric(row.metrics.get(b))
            )]
            if len(values) >= 12:
                x, y = np.asarray(values).T
                if np.std(x) > 1e-9 and np.std(y) > 1e-9:
                    findings.append({"metrics": [a, b], "correlation": round(float(np.corrcoef(x, y)[0, 1]), 3), "aligned_rows": len(values)})
        return {"pairwise_correlations": findings, "interpretation": "Association only."} if findings else {}

    def get_device_health(self):
        return {"connection": self.device.connection_status, "recorded_samples": len(self.rows),
                "last_heartbeat": self.device.last_seen_at.isoformat() if self.device.last_seen_at else None}

    def verify_system_recovery(self):
        prediction = self.prediction
        if prediction is None:
            return {}
        newer = [row for row in self.rows if row.observed_at > prediction.observed_at]
        if not newer:
            return {"status": "Waiting for new telemetry"}
        updated = newer[-1].metrics.get("ram_available_bytes")
        return {"status": "Follow-up observed", "new_samples": len(newer), "latest_ram_available_bytes": updated}

    def registry(self):
        return {
            "get_cpu_metrics": lambda: self.recent(CPU),
            "get_cpu_history": lambda: self.history(CPU),
            "get_memory_metrics": lambda: self.recent(MEMORY),
            "get_memory_history": lambda: self.history(MEMORY),
            "get_gpu_metrics": lambda: self.recent(GPU),
            "get_disk_metrics": lambda: self.recent(DISK),
            "get_network_metrics": lambda: self.recent(NETWORK),
            "get_running_processes": lambda: self.process_list("ram_bytes"),
            "get_top_cpu_processes": lambda: self.process_list("cpu_pct"),
            "get_top_memory_processes": lambda: self.process_list("ram_bytes"),
            "get_temperature_history": lambda: self.history(TEMPERATURE),
            "get_system_logs": lambda: self.recent(("system_error_events",)),
            "get_application_logs": lambda: self.recent(("application_error_events",)),
            "get_historical_metrics": lambda: self.history(CPU + MEMORY + GPU + DISK + NETWORK),
            "get_previous_incidents": self.previous,
            "get_device_health": self.get_device_health,
            "analyze_metric_correlations": self.correlations,
            "verify_system_recovery": self.verify_system_recovery,
        }
