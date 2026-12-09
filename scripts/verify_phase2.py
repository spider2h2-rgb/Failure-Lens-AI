"""Local hardware and HTTP/WebSocket smoke test using an isolated SQLite database."""

import asyncio
import json
from contextlib import suppress
import os
import socket
import statistics
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def test_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def run():
    workspace = ROOT / ".local-qa" / f"phase2-{uuid4().hex[:10]}"
    workspace.mkdir(parents=True)
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings",
        FAILURELENS_SQLITE_PATH=str(workspace / "qa.sqlite3"),
        APP_ENV="local",
        DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
    )

    import django

    django.setup()
    from asgiref.sync import async_to_sync
    from channels.testing import WebsocketCommunicator
    from django.conf import settings
    from django.core.management import call_command
    from django.test import Client
    from django.urls import reverse
    from django.utils import timezone
    from accounts.models import User
    from config.asgi import application
    from datasets.artifacts import read_parquet
    from datasets.models import Dataset
    from devices.models import DeviceRegistration
    from monitoring.models import CollectionSession, TelemetryReading
    from preprocessing.models import PreprocessingJob

    call_command("migrate", verbosity=0, interactive=False)
    account = User.objects.create_user("hardware_qa", "hardware-qa@example.test", "Local-Hardware-QA-672")
    client = Client()
    client.force_login(account)
    registration = client.post(reverse("dashboard:connect_device"), {
        "label": "Windows hardware QA", "platform": "Windows", "device_type": "laptop",
    })
    assert registration.status_code == 302, registration.status_code
    device = DeviceRegistration.objects.get(owner=account)
    import re

    detail = client.get(registration["Location"]).content.decode()
    token = re.search(r'value="([a-f0-9]{64})" aria-label="One-time enrollment credential"', detail).group(1)
    client.post(reverse("dashboard:collection"), {"device": device.pk, "name": "Live collector QA", "workload": "idle"})
    capture = CollectionSession.objects.get(device=device)
    port = test_port()
    origin = f"http://127.0.0.1:{port}"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    async def websocket_check():
        cookie = f"{settings.SESSION_COOKIE_NAME}={client.cookies[settings.SESSION_COOKIE_NAME].value}".encode()
        uri = f"/ws/monitoring/{device.pk}/"
        stream = WebsocketCommunicator(application, uri, headers=[
            (b"origin", b"http://testserver"), (b"cookie", cookie),
        ])
        accepted, _ = await stream.connect()
        assert accepted
        try:
            first = await stream.receive_json_from(timeout=5)
            for _ in range(4):
                latest = await stream.receive_json_from(timeout=16)
                if latest["status"] == "Online" and latest["observed_at"] != first["observed_at"]:
                    assert "cpu_pct" in latest["metrics"]
                    return
            raise AssertionError("No new hardware metrics reached the WebSocket.")
        finally:
            with suppress(asyncio.CancelledError):
                await stream.disconnect()

    with (workspace / "server.log").open("wb") as log:
        server = subprocess.Popen(
            [sys.executable, "-u", "-B", "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, creationflags=flags,
        )
        collector = None
        try:
            deadline = monotonic() + 20
            while monotonic() < deadline:
                try:
                    with urlopen(origin + "/", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, OSError):
                    sleep(.25)
            else:
                raise RuntimeError("ASGI server did not become ready.")
            collector_env = {**os.environ, "FAILURELENS_DEVICE_TOKEN": token}
            with (workspace / "collector.log").open("wb") as collected:
                collector = subprocess.Popen(
                    [sys.executable, "-u", "-B", "-m", "collector", "run", "--url", origin,
                     "--device", str(device.pk), "--state", str(workspace / "buffer"), "--interval", "2",
                     "--samples", "7", "--processes"],
                    cwd=ROOT, env=collector_env, creationflags=flags, stdout=collected, stderr=subprocess.STDOUT,
                )
            async_to_sync(websocket_check)()
            if collector.wait(timeout=35):
                raise RuntimeError("Collector did not finish successfully.")
            records = list(TelemetryReading.objects.filter(device=device).order_by("observed_at"))
            assert len(records) == 7, len(records)
            assert any("net_recv_bps" in item.metrics for item in records)
            assert any("disk_read_bps" in item.metrics for item in records)
            device.refresh_from_db()
            assert device.connection_status == "Online"
            client.post(reverse("dashboard:capture_control", args=[capture.pk, "stop"]))
            client.post(reverse("dashboard:capture_control", args=[capture.pk, "save"]))
            version = Dataset.objects.get(owner=account).versions.get()
            assert version.record_count == len(records)
            response = client.post(reverse("dashboard:dataset_process", args=[version.dataset_id, version.version]), {
                "timestamp": "observed_at", "timestamp_unit": "iso", "entity": "device_id",
                "numeric": ["cpu_pct", "ram_pct", "gpu_pct"] if "gpu_pct" in version.schema else ["cpu_pct", "ram_pct"],
                "missing": "preserve", "gap_seconds": 15, "align_seconds": 0,
                "window": 3, "train_fraction": .7, "scale": "on",
            })
            assert response.status_code == 302
            call_command("monitoring_worker", "--once", verbosity=0)
            job = PreprocessingJob.objects.get(version=version)
            assert job.status == "succeeded", job.error
            processed = read_parquet(job.artifact.parquet_bytes)
            assert len(processed) == len(records)
            times = [item.metrics["sampling_ms"] for item in records]
            gpu_names = sorted({gpu["name"] for item in records for gpu in item.metrics.get("gpus", [])})
            print(json.dumps({
                "telemetry_records": len(records), "websocket_update": True, "processed_rows": len(processed),
                "sample_median_ms": round(statistics.median(times), 1), "sample_max_ms": round(max(times), 1),
                "collector_peak_mib": round(max(item.metrics["collector_rss_bytes"] for item in records) / 1048576, 1),
                "gpus": gpu_names, "process_summaries": any("processes" in item.metrics for item in records),
                "cpu_temperature_available": any("cpu_temp_c" in item.metrics for item in records),
                "device_last_seen": bool(device.last_seen_at and device.last_seen_at <= timezone.now()),
                "qa_workspace": str(workspace.relative_to(ROOT)),
            }, indent=2))
        finally:
            if collector is not None and collector.poll() is None:
                collector.terminate()
                collector.wait(timeout=10)
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    run()
