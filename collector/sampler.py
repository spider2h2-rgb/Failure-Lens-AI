import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, process_time, time

import psutil

from .hardware import nvidia_command, nvidia_gpus, nvidia_process_memory, thermal_sensors, utc_string, windows_event_counts
from .schema import METRICS, valid_metric


class Sampler:
    def __init__(self, *, processes=False, connections=False, events=False, slow_interval=30):
        self.include_processes = processes
        self.include_connections = connections
        self.include_events = events
        self.slow_interval = slow_interval
        self.next_slow = 0
        self.next_events = 0
        self.previous_counters = None
        self.process_cpu = {}
        self.process = psutil.Process()
        self.nvidia = nvidia_command()
        self.gpus = None
        self.sensors = {}
        self.event_counts = {}
        self.diagnostic_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sensors")
        self.diagnostics = None
        self.diagnostics_at = None
        psutil.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None, percpu=True)

    def counters(self, now):
        disk = psutil.disk_io_counters()
        network = psutil.net_io_counters()
        counters = {}
        if disk:
            counters.update(
                disk_read_bytes=disk.read_bytes, disk_write_bytes=disk.write_bytes,
                disk_read_ops=disk.read_count, disk_write_ops=disk.write_count,
            )
            if hasattr(disk, "busy_time"):
                counters["disk_busy_ms"] = disk.busy_time
        if network:
            counters.update(
                net_sent_bytes=network.bytes_sent, net_recv_bytes=network.bytes_recv,
                net_errors_in=network.errin, net_errors_out=network.errout,
                net_dropped_in=network.dropin, net_dropped_out=network.dropout,
            )
        values = {name: value for name, value in counters.items() if name in METRICS}
        if self.previous_counters:
            previous_time, previous = self.previous_counters
            elapsed = now - previous_time
            for counter, result in {
                "disk_read_bytes": "disk_read_bps", "disk_write_bytes": "disk_write_bps",
                "disk_read_ops": "disk_read_iops", "disk_write_ops": "disk_write_iops",
                "net_sent_bytes": "net_sent_bps", "net_recv_bytes": "net_recv_bps",
                "disk_busy_ms": "disk_busy_pct",
            }.items():
                if elapsed > 0 and counter in counters and counter in previous:
                    delta = counters[counter] - previous[counter]
                    if delta >= 0:
                        rate = delta / elapsed
                        values[result] = min(rate / 10, 100) if counter == "disk_busy_ms" else rate
        self.previous_counters = now, counters
        return values

    def sample_processes(self, now, total_ram):
        attributes = ("pid", "name", "cpu_times", "memory_info", "create_time", "status")
        memory = nvidia_process_memory(self.nvidia)
        old = self.process_cpu
        self.process_cpu = {}
        items = []
        iterator = psutil.process_iter(attributes, ad_value=None)
        for process in iterator:
            record = process.info
            if record["memory_info"] is None or record["create_time"] is None:
                continue
            identity = record["pid"], record["create_time"]
            cpu = record["cpu_times"]
            used = cpu.user + cpu.system if cpu else None
            previous = old.get(identity)
            if used is not None:
                self.process_cpu[identity] = now, used
            cpu_pct = (used - previous[1]) * 100 / (now - previous[0]) if (
                previous and used is not None and now > previous[0] and used >= previous[1]
            ) else None
            rows = {
                "pid": record["pid"], "name": str(record["name"] or "")[:100], "cpu_pct": cpu_pct,
                "ram_bytes": record["memory_info"].rss, "created_at": utc_string(record["create_time"]),
                "status": str(record["status"] or "")[:32],
            }
            if record["pid"] in memory:
                rows["gpu_vram_bytes"] = memory[record["pid"]]
            items.append(rows)
        by_memory = sorted(items, key=lambda row: row["ram_bytes"], reverse=True)
        by_cpu = sorted(items, key=lambda row: row["cpu_pct"] or 0, reverse=True)
        top = {row["pid"]: row for row in [*by_cpu[:10], *by_memory[:10]]}
        pct = min(100, sum(row["ram_bytes"] for row in by_memory[:10]) * 100 / total_ram)
        return list(top.values()), pct

    def collect_diagnostics(self, now, total_ram, query_events):
        try:
            sensors = thermal_sensors(psutil)
        except (psutil.Error, OSError):
            sensors = {}
        processes, top_memory = None, None
        if self.include_processes:
            try:
                processes, top_memory = self.sample_processes(now, total_ram)
            except (psutil.Error, OSError):
                pass
        if self.include_connections:
            try:
                sensors["inet_connections"] = len(psutil.net_connections(kind="inet"))
            except (psutil.Error, OSError):
                pass
        gpus = nvidia_gpus(self.nvidia)
        events = windows_event_counts() if query_events else None
        return now, sensors, gpus, processes, top_memory, events

    def close(self):
        self.diagnostic_pool.shutdown(wait=True, cancel_futures=True)

    def sample(self, *, wait_for_sensors=False):
        started, cpu_started = monotonic(), process_time()
        ram = psutil.virtual_memory()
        try:
            swap = psutil.swap_memory()
        except (RuntimeError, psutil.Error, OSError):
            swap = None
        disk = psutil.disk_usage(Path(os.path.abspath(os.sep)).anchor)
        freq = psutil.cpu_freq()
        battery_getter = getattr(psutil, "sensors_battery", None)
        battery = battery_getter() if battery_getter else None
        metrics = {
            "cpu_pct": psutil.cpu_percent(), "cpu_cores_pct": psutil.cpu_percent(percpu=True)[:256],
            "cpu_mhz": freq.current if freq and freq.current > 0 else None,
            "cpu_physical_cores": psutil.cpu_count(logical=False), "cpu_logical_cores": psutil.cpu_count(),
            "ram_total_bytes": ram.total, "ram_available_bytes": ram.available,
            "ram_used_bytes": ram.used, "ram_pct": ram.percent,
            "swap_used_bytes": swap.used if swap else None,
            "swap_total_bytes": swap.total if swap else None,
            "swap_in_bytes": swap.sin if (swap and os.name != "nt") else None,
            "swap_out_bytes": swap.sout if (swap and os.name != "nt") else None,
            "disk_total_bytes": disk.total, "disk_used_bytes": disk.used, "disk_free_bytes": disk.free,
            "battery_pct": battery.percent if battery else None, "uptime_s": max(0, time() - psutil.boot_time()),
            "process_count": len(psutil.pids()),
        }
        metrics.update(self.counters(started))
        if self.diagnostics is None and started >= self.next_slow:
            self.next_slow = started + self.slow_interval
            query_events = self.include_events and started >= self.next_events
            if query_events:
                self.next_events = started + 300
            self.diagnostics = self.diagnostic_pool.submit(self.collect_diagnostics, started, ram.total, query_events)
        if self.diagnostics is not None and (self.diagnostics.done() or wait_for_sensors):
            observed, sensors, gpus, processes, top_ram, events = self.diagnostics.result()
            self.diagnostics = None
            self.diagnostics_at, self.sensors, self.gpus = observed, sensors, gpus
            if events is not None:
                self.event_counts = events
            if processes is not None and started - observed <= self.slow_interval * 2:
                metrics["processes"], metrics["process_top10_ram_pct"] = processes, top_ram
        if self.diagnostics_at is not None and started - self.diagnostics_at <= self.slow_interval * 2:
            metrics.update(self.sensors)
            if self.gpus:
                metrics["gpus"] = self.gpus
                metrics["gpu_sample_age_s"] = max(0, started - self.diagnostics_at)
                metrics.update({key: value for key, value in self.gpus[0].items() if key in METRICS})
        metrics.update(self.event_counts)
        metrics["collector_rss_bytes"] = self.process.memory_info().rss
        metrics["collector_cpu_ms"] = (process_time() - cpu_started) * 1000
        metrics["sampling_ms"] = (monotonic() - started) * 1000
        return {
            name: value for name, value in metrics.items()
            if name not in METRICS or value is not None and valid_metric(name, value)
        }
