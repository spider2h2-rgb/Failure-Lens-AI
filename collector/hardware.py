"""Optional sensors. Missing readings remain absent."""

import os
import platform
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def command_output(executable, args, timeout=2):
    if executable is None:
        return None
    try:
        output = subprocess.run(
            [executable, *args], stdin=subprocess.DEVNULL, capture_output=True, check=True,
            timeout=timeout, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return output.stdout


def nvidia_command():
    executable = shutil.which("nvidia-smi")
    if executable is None and os.name == "nt":
        program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        candidate = program_files / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"
        if candidate.is_file():
            executable = str(candidate)
    return executable


def nvidia_gpus(executable):
    fields = (
        "index", "name", "utilization.gpu", "temperature.gpu",
        "memory.used", "memory.free", "memory.total", "fan.speed",
    )
    output = command_output(executable, [
        "--query-gpu=" + ",".join(fields), "--format=csv,noheader,nounits",
    ])
    if output is None:
        return None
    rows = []
    for line in output.splitlines()[:16]:
        values = [part.strip() for part in line.split(",")]
        if len(values) != len(fields) or not values[0].isdigit():
            continue
        row = {"index": int(values[0]), "name": values[1][:100]}
        for key, value, multiplier in zip(
            ("gpu_pct", "gpu_temp_c", "gpu_vram_used_bytes", "gpu_vram_free_bytes", "gpu_vram_total_bytes", "gpu_fan_pct"),
            values[2:], (1, 1, 1048576, 1048576, 1048576, 1), strict=True,
        ):
            try:
                row[key] = int(value) * multiplier
            except ValueError:
                continue
        rows.append(row)
    return rows or None


def nvidia_process_memory(executable):
    result = command_output(executable, [
        "--query-compute-apps=pid,used_gpu_memory", "--format=csv,noheader,nounits",
    ])
    memory = {}
    for line in (result or "").splitlines()[:128]:
        fields = [value.strip() for value in line.split(",")]
        if len(fields) == 2 and all(value.isdigit() for value in fields):
            pid, mib = map(int, fields)
            memory[pid] = memory.get(pid, 0) + mib * 1048576
    return memory


def windows_event_counts():
    if platform.system() != "Windows":
        return {}
    executable = shutil.which("powershell.exe")
    if executable is None:
        return {}
    values = {}
    for log, metric in (("System", "system_error_events"), ("Application", "application_error_events")):
        # Emit only an aggregate count from a fixed OS event channel.
        script = (
            f"$filter = @{{LogName='{log}'; Level=1,2; StartTime=(Get-Date).AddMinutes(-5)}};"
            "try { @(Get-WinEvent -FilterHashtable $filter -MaxEvents 200 -ErrorAction Stop).Count }"
            " catch { if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound,*') { 0 } }"
        )
        raw = (command_output(executable, ["-NoProfile", "-NonInteractive", "-Command", script], 4) or "").strip()
        if raw.isdigit():
            values[metric] = int(raw)
    return values


def thermal_sensors(psutil):
    results = {}
    temperatures = getattr(psutil, "sensors_temperatures", None)
    if temperatures:
        for name, readings in temperatures().items():
            numeric = [item.current for item in readings if item.current is not None]
            if numeric:
                results["hardware_temp_c"] = max(results.get("hardware_temp_c", -100), max(numeric))
                if name in {"coretemp", "k10temp", "zenpower", "cpu_thermal"}:
                    results["cpu_temp_c"] = max(results.get("cpu_temp_c", -100), max(numeric))
    fans = getattr(psutil, "sensors_fans", None)
    if fans:
        speeds = [fan.current for group in fans().values() for fan in group if fan.current is not None]
        if speeds:
            results["fan_rpm"] = max(speeds)
    return results


def utc_string(epoch):
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()
