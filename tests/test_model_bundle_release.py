import json
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from unittest import skipUnless
from uuid import uuid4

import pandas as pd
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from collector.schema import VERSION
from datasets.models import Dataset
from datasets.services import store_version
from decision_engine.deployment import approve, deploy
from decision_engine.inference import evaluate_one
from decision_engine.models import DeviceIntelligence, Prediction
from devices.credentials import issue, secret_for
from devices.models import DeviceRegistration
from ml_engine.artifacts import load_model, verify_payload
from ml_engine.specs import config_for
from ml_engine.training import dependencies_ready, enqueue, train_one

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "golden_readings.json"


def _training_frame():
    start = datetime(2025, 2, 1, tzinfo=dt_timezone.utc)
    rows = []
    for session in range(3):
        for idx in range(32):
            high = idx >= 16
            rows.append({
                "observed_at": (start + timedelta(seconds=120 * session + idx)).isoformat(),
                "device_id": "golden-device",
                "session_id": f"release-session-{session}",
                "cpu_pct": (88.0 if high else 18.0) + (idx % 3),
                "ram_pct": (92.0 if high else 42.0) + (idx % 4) * 0.5,
                "workload": "high_load" if high else "normal",
                "normal_review": "normal",
            })
    return pd.DataFrame(rows)


@skipUnless(dependencies_ready("xgboost") and dependencies_ready("lstm"), "AI model dependencies not installed")
@override_settings(LOCAL=True, ALLOWED_HOSTS=["localhost", "testserver"])
class ModelBundleReleaseTests(TestCase):
    """Tier 2 model release gate: train real bundles, verify integrity, predict on golden readings, upgrade & rollback."""

    def test_real_model_bundle_train_load_predict_and_rollback(self):
        cases = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["cases"]
        owner = User.objects.create_user("release_owner", "release@example.test", "Release-Pass-2026")
        device = DeviceRegistration(owner=owner, label="Release Gate Laptop", interval_seconds=5)
        nonce = issue(device)
        device.save()
        token = secret_for(device.pk, nonce)

        dataset = Dataset.objects.create(owner=owner, device=device, name="Golden release training", scope="personal")
        frame = _training_frame()
        v_cls = store_version(None, dataset, frame, label="workload")
        v_dl = store_version(None, dataset, frame, label="normal_review")

        cfg = config_for({
            "positive": "high_load",
            "metrics": ["cpu_pct", "ram_pct"],
            "cadence_seconds": 1,
            "gap_seconds": 2,
            "label": "workload",
            "horizon_seconds": 0,
            "window": 4,
            "verified": True,
            "trees": 15,
            "epochs": 2,
        })

        job_v1 = enqueue(owner, v_cls, algorithm="random_forest", task="normal_workload", config=cfg)
        self.assertTrue(train_one(resource_check=False))
        job_v1.refresh_from_db()
        self.assertEqual(job_v1.state, "completed", job_v1.error)

        job_v2 = enqueue(owner, v_cls, algorithm="xgboost", task="normal_workload", config=cfg)
        self.assertTrue(train_one(resource_check=False))
        job_v2.refresh_from_db()
        self.assertEqual(job_v2.state, "completed", job_v2.error)

        job_dl = enqueue(owner, v_dl, algorithm="lstm", task="normal_anomaly",
                         config=cfg | {"label": "normal_review", "positive": "normal"})
        self.assertTrue(train_one(resource_check=False))
        job_dl.refresh_from_db()
        self.assertEqual(job_dl.state, "completed", job_dl.error)

        v1 = job_v1.model_version
        v2 = job_v2.model_version
        dl = job_dl.model_version

        for mv in (v1, v2, dl):
            verify_payload(mv, bytes(mv.artifact.payload))
            loaded = load_model(mv)
            self.assertIsNotNone(loaded)
            approve(owner, mv)
            mv.refresh_from_db()

        deploy(owner, device, "ml", v1)
        deploy(owner, device, "dl", dl)

        api = APIClient()
        url = reverse("collect_telemetry", args=[device.pk])
        now = timezone.now()
        stream = uuid4()

        def build_batch(case_list, start_seq):
            samples = []
            for offset, case_name in enumerate(case_list):
                c = cases[case_name]
                metrics = dict(c["metrics"])
                samples.append({
                    "stream_id": str(stream),
                    "sequence": start_seq + offset,
                    "observed_at": (now - timedelta(seconds=20 - (start_seq + offset))).isoformat(),
                    "schema_version": VERSION,
                    "metrics": metrics,
                    "available": sorted(metrics),
                    "units": dict(c["units"]),
                })
            return api.post(url, {"samples": samples}, format="json", HTTP_HOST="localhost",
                            REMOTE_ADDR="127.0.0.1", HTTP_AUTHORIZATION=f"Bearer {token}")

        # 1. Predict with v1 (Random Forest) on normal + missing_temperature golden readings
        self.assertEqual(build_batch(["normal_reading", "normal_reading", "normal_reading", "missing_temperature"], 1).status_code, 200)
        self.assertTrue(evaluate_one())
        p1 = Prediction.objects.filter(device=device).first()
        self.assertEqual(p1.ml_status, "Computed")
        self.assertEqual(p1.ml_model_id, v1.pk)
        self.assertTrue(p1.attribution)

        # 2. Upgrade to v2 (XGBoost) and predict on high_load_reading golden sequence
        deploy(owner, device, "ml", v2)
        DeviceIntelligence.objects.filter(device=device).update(due_at=timezone.now())
        self.assertEqual(build_batch(["high_load_reading", "high_load_reading", "high_load_reading", "high_load_reading"], 5).status_code, 200)
        self.assertTrue(evaluate_one())
        p2 = Prediction.objects.filter(device=device).first()
        self.assertEqual(p2.ml_status, "Computed")
        self.assertEqual(p2.ml_model_id, v2.pk)
        self.assertEqual(p2.attribution[0]["method"], "TreeSHAP raw log-odds")

        self.client.force_login(owner)
        self.assertEqual(self.client.get(reverse("dashboard:intelligence_predictions")).status_code, 200)

        # 3. Roll back to v1 and verify rolled-back bundle still produces real Computed predictions
        deploy(owner, device, "ml", rollback=True)
        device.intelligence.refresh_from_db()
        self.assertEqual(device.intelligence.ml_model_id, v1.pk)
        DeviceIntelligence.objects.filter(device=device).update(due_at=timezone.now())
        self.assertEqual(build_batch(["normal_reading"], 9).status_code, 200)
        self.assertTrue(evaluate_one())
        p3 = Prediction.objects.filter(device=device).first()
        self.assertEqual(p3.ml_status, "Computed")
        self.assertEqual(p3.ml_model_id, v1.pk)
