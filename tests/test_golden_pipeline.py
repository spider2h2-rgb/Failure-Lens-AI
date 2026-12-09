import json
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pandas as pd
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from ai_agent.models import Investigation
from collector.schema import VERSION
from decision_engine.inference import evaluate_one
from decision_engine.models import DeviceIntelligence, Prediction
from devices.credentials import issue, secret_for
from devices.models import DeviceRegistration
from incidents.models import Incident
from monitoring.models import PipelineEvent, TelemetryReading
from notifications.models import Notification
from preprocessing.pipeline import transform

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "golden_readings.json"


def load_golden_cases():
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["cases"]


def build_sample(case_data, *, sequence=1, stream_id=None, observed_at=None):
    metrics = dict(case_data["metrics"])
    return {
        "stream_id": str(stream_id or uuid4()),
        "sequence": sequence,
        "observed_at": (observed_at or timezone.now()).isoformat(),
        "schema_version": VERSION,
        "metrics": metrics,
        "available": sorted(metrics),
        "units": dict(case_data["units"]),
    }


@override_settings(LOCAL=True, ALLOWED_HOSTS=["localhost", "testserver"])
class GoldenPipelineTests(TestCase):
    """Tier 1 PR gate: fixed reading -> validation -> prediction -> dashboard status."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cases = load_golden_cases()

    def setUp(self):
        self.owner = User.objects.create_user("golden_owner", "golden@example.test", "Golden-Pass-2026")
        self.device = DeviceRegistration(owner=self.owner, label="Golden Test Laptop", interval_seconds=5)
        nonce = issue(self.device)
        self.device.save()
        self.token = secret_for(self.device.pk, nonce)
        self.api = APIClient()
        DeviceIntelligence.objects.create(device=self.device, critical_ram_floor_pct=2.0, interval_seconds=15)

    def _post_samples(self, *samples):
        return self.api.post(
            reverse("collect_telemetry", args=[self.device.pk]),
            {"samples": list(samples)},
            format="json",
            HTTP_HOST="localhost",
            REMOTE_ADDR="127.0.0.1",
            HTTP_AUTHORIZATION=f"Bearer {self.token}",
        )

    def test_normal_reading_end_to_end_pipeline(self):
        sample = build_sample(self.cases["normal_reading"], sequence=1)
        resp = self._post_samples(sample)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["accepted"], 1)

        self.assertTrue(evaluate_one())
        pred = Prediction.objects.get(device=self.device)
        self.assertNotEqual(pred.state, "Critical")
        self.assertTrue(PipelineEvent.objects.filter(owner=self.owner, device_id=self.device.pk, stage="telemetry.stored").exists())
        self.assertTrue(PipelineEvent.objects.filter(owner=self.owner, device_id=self.device.pk, stage="adaptive.decided").exists())

        self.client.force_login(self.owner)
        snap = self.client.get(reverse("device_snapshot", args=[self.device.pk]))
        self.assertEqual(snap.status_code, 200)
        self.assertEqual(snap.json()["metrics"]["cpu_pct"], 22.4)
        self.assertEqual(snap.json()["metrics"]["cpu_temp_c"], 54.0)

        for route in (
            reverse("dashboard:user"),
            reverse("dashboard:user_system_health"),
            reverse("dashboard:intelligence_predictions"),
            reverse("pipeline_events_api") + f"?device={self.device.pk}",
        ):
            page = self.client.get(route)
            self.assertEqual(page.status_code, 200, route)

        health_html = self.client.get(reverse("dashboard:user_system_health")).content.decode("utf-8")
        self.assertIn("22.40%", health_html)
        self.assertIn("54 °C", health_html)

    def test_high_load_reading_triggers_risk_incident_and_dashboard_update(self):
        now = timezone.now()
        stream = uuid4()
        s1 = build_sample(self.cases["high_load_reading"], sequence=1, stream_id=stream, observed_at=now - timedelta(seconds=3))
        s2 = build_sample(self.cases["high_load_reading"], sequence=2, stream_id=stream, observed_at=now)
        resp = self._post_samples(s1, s2)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["accepted"], 2)

        self.assertTrue(evaluate_one())
        pred = Prediction.objects.get(device=self.device)
        self.assertEqual(pred.state, "Critical")
        self.assertTrue(Incident.objects.filter(device=self.device, severity="Critical", state="open").exists())
        self.assertEqual(Notification.objects.filter(recipient=self.owner).count(), 1)
        self.assertEqual(Investigation.objects.filter(incident__device=self.device).count(), 1)

        self.client.force_login(self.owner)
        preds_page = self.client.get(reverse("dashboard:intelligence_predictions"))
        self.assertContains(preds_page, "Critical")
        health_page = self.client.get(reverse("dashboard:user_system_health"))
        self.assertContains(health_page, "94.50%")
        self.assertContains(health_page, "Critical")

    def test_missing_temperature_never_coerced_to_zero_across_pipeline(self):
        sample = build_sample(self.cases["missing_temperature"], sequence=1)
        resp = self._post_samples(sample)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["accepted"], 1)

        reading = TelemetryReading.objects.get(device=self.device)
        self.assertNotIn("cpu_temp_c", reading.metrics)
        self.assertNotIn("gpu_temp_c", reading.metrics)
        self.assertNotIn("hardware_temp_c", reading.metrics)

        self.assertTrue(evaluate_one())
        self.client.force_login(self.owner)
        snap = self.client.get(reverse("device_snapshot", args=[self.device.pk])).json()
        self.assertNotIn("cpu_temp_c", snap["metrics"])

        health_html = self.client.get(reverse("dashboard:user_system_health")).content.decode("utf-8")
        self.assertIn("Unavailable", health_html)
        self.assertNotIn("0 °C", health_html)
        self.assertNotIn("0.0 °C", health_html)

        mon_html = self.client.get(reverse("dashboard:monitoring"), {"device": self.device.pk}).content.decode("utf-8")
        self.assertIn("Unavailable", mon_html)
        self.assertNotIn("0 °C", mon_html)

        # Preprocessing must flag missing cpu_temp_c rather than coercing to zero.
        frame = pd.DataFrame([
            {"observed_at": (timezone.now() - timedelta(seconds=5)).isoformat(), "cpu_pct": 22.4, "ram_pct": 48.5, "cpu_temp_c": 54.0},
            {"observed_at": timezone.now().isoformat(), "cpu_pct": 31.2, "ram_pct": 52.0, "cpu_temp_c": None},
        ])
        processed, _, _, _ = transform(frame, {
            "timestamp": "observed_at", "timestamp_unit": "iso", "entity": "", "label": "",
            "numeric": ["cpu_pct", "ram_pct", "cpu_temp_c"], "align_seconds": 0,
            "gap_seconds": 30, "missing": "none", "scale": False, "window": 2, "train_fraction": 0.5,
        })
        self.assertTrue(bool(processed["fl_missing_cpu_temp_c"].iloc[-1]))
        self.assertTrue(pd.isna(processed["cpu_temp_c"].iloc[-1]))

        # Out-of-range temperature must be rejected by validator with 422.
        bad = build_sample(self.cases["normal_reading"], sequence=2)
        bad["metrics"]["cpu_temp_c"] = 999.0
        self.assertEqual(self._post_samples(bad).status_code, 422)
