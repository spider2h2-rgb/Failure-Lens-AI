"""Pre-deployment staging smoke check: login, sample prediction, dashboard update, and missing-sensor verification."""

import argparse
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from http.cookiejar import CookieJar
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "golden_readings.json"


def run_local():
    with tempfile.TemporaryDirectory(prefix="failurelens-staging-", ignore_cleanup_errors=True) as tmp:
        db_path = Path(tmp) / "staging.sqlite3"
        os.environ.update(
            DJANGO_SETTINGS_MODULE="config.settings",
            FAILURELENS_SQLITE_PATH=str(db_path),
            APP_ENV="local",
            DJANGO_DEBUG="true",
            DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
        )
        import django
        django.setup()
        from django.core.management import call_command
        from django.db import connections
        from django.test import Client
        from django.utils import timezone
        from accounts.models import User
        from collector.schema import VERSION
        from decision_engine.inference import evaluate_one
        from decision_engine.models import DeviceIntelligence, Prediction
        from devices.credentials import issue, secret_for
        from devices.models import DeviceRegistration
        from monitoring.models import TelemetryReading

        call_command("migrate", verbosity=0, interactive=False)
        password = "Staging-Smoke-Password-901"
        user = User.objects.create_user("staging_user", "staging@example.test", password)
        device = DeviceRegistration(owner=user, label="Staging Probe Host", interval_seconds=5)
        nonce = issue(device)
        device.save()
        token = secret_for(device.pk, nonce)
        DeviceIntelligence.objects.create(device=device, critical_ram_floor_pct=2.0)

        client = Client()
        assert client.get("/", HTTP_HOST="localhost").status_code == 200
        login_resp = client.post("/accounts/login/", {"identifier": user.email, "password": password}, HTTP_HOST="localhost")
        assert login_resp.status_code == 302, f"Expected login redirect, got {login_resp.status_code}"

        cases = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["cases"]
        stream = str(uuid4())
        samples = []
        for idx, name in enumerate(("normal_reading", "missing_temperature"), start=1):
            c = cases[name]
            metrics = dict(c["metrics"])
            samples.append({
                "stream_id": stream,
                "sequence": idx,
                "observed_at": timezone.now().isoformat(),
                "schema_version": VERSION,
                "metrics": metrics,
                "available": sorted(metrics),
                "units": dict(c["units"]),
            })
        ingest_resp = client.post(
            f"/api/v1/devices/{device.pk}/telemetry/",
            data=json.dumps({"samples": samples}),
            content_type="application/json",
            HTTP_HOST="localhost",
            REMOTE_ADDR="127.0.0.1",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
        assert ingest_resp.status_code == 200 and ingest_resp.json()["accepted"] == 2
        assert evaluate_one()
        latest = TelemetryReading.objects.filter(device=device).order_by("-sequence").first()
        assert "cpu_temp_c" not in latest.metrics, "Missing temperature must never become 0"
        assert Prediction.objects.filter(device=device).exists()

        for route in ("/dashboard/user/", "/dashboard/user/system-health/", "/dashboard/user/predictions/"):
            resp = client.get(route, HTTP_HOST="localhost")
            assert resp.status_code == 200, f"{route} returned {resp.status_code}"

        pred_state = Prediction.objects.get(device=device).state
        connections.close_all()
        print(json.dumps({"mode": "local", "status": "ok", "prediction_state": pred_state}))


def run_remote(base_url, email, password):
    origin = base_url.rstrip("/")
    jar = CookieJar()
    opener = build_opener(HTTPCookieProcessor(jar))

    with opener.open(f"{origin}/accounts/login/", timeout=10) as resp:
        assert resp.status == 200
        html = resp.read().decode("utf-8", errors="replace")
    match = re.search(r'name=["\']csrfmiddlewaretoken["\']\s+value=["\']([^"\']+)["\']', html)
    if not match:
        raise RuntimeError("Could not find CSRF token on login page.")
    body = urlencode({"csrfmiddlewaretoken": match.group(1), "identifier": email, "password": password}).encode("utf-8")
    req = Request(f"{origin}/accounts/login/", data=body, headers={
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": f"{origin}/accounts/login/",
    })
    with opener.open(req, timeout=10) as resp:
        assert resp.status == 200

    for path in ("/dashboard/user/", "/dashboard/user/predictions/", "/api/v1/pipeline/events/"):
        try:
            with opener.open(f"{origin}{path}", timeout=10) as resp:
                assert resp.status == 200, f"{path} returned {resp.status}"
        except (HTTPError, URLError) as exc:
            raise RuntimeError(f"Staging check failed at {path}: {exc}") from exc
    print(json.dumps({"mode": "remote", "url": origin, "status": "ok"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="Run isolated local staging smoke check.")
    parser.add_argument("--url", help="Base URL of staging server.")
    parser.add_argument("--email", help="Staging user email.")
    parser.add_argument("--password", help="Staging user password.")
    args = parser.parse_args()
    if args.url:
        if not args.email or not args.password:
            raise SystemExit("--email and --password are required with --url")
        run_remote(args.url, args.email, args.password)
    else:
        run_local()
