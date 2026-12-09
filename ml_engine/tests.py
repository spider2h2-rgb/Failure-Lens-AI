from datetime import datetime, timedelta, timezone
from hashlib import sha256
from unittest import skipUnless

import pandas as pd
from django.test import TestCase

from accounts.models import User
from datasets.models import Dataset
from datasets.services import store_version
from devices.models import DeviceRegistration
from decision_engine.deployment import approve, deploy

from .artifacts import load_model, verify_payload
from .data import prepare
from .specs import TrainingError, config_for
from .training import dependencies_ready, enqueue, train_one


def fixture_data(overlap=False):
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = []
    for group in range(3):
        for index in range(32):
            stamp = start + timedelta(seconds=(12 if overlap else 100) * group + index)
            rows.append({
                "observed_at": stamp.isoformat(), "device_id": f"fixture-{group}" if overlap else "fixture", "session_id": f"session-{group}",
                "cpu_pct": 10 + (index % 3) + 35 * (index >= 16), "ram_pct": 20 + index / 4,
                "normal_workload": "high" if index >= 16 else "low",
            })
    return pd.DataFrame(rows)


class TrainingContractTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("model_owner", "model@example.test", "Personal-Training-716")
        self.device = DeviceRegistration.objects.create(owner=self.owner, label="Test device")
        self.dataset = Dataset.objects.create(owner=self.owner, device=self.device, name="Isolated unit fixture", scope="personal")
        self.config = config_for({
            "positive": "high", "metrics": ["cpu_pct", "ram_pct"], "cadence_seconds": 1, "gap_seconds": 2,
            "label": "normal_workload", "horizon_seconds": 0, "window": 4, "verified": True, "trees": 12,
        })

    def test_splits_reject_overlapping_sessions_and_unverified_labels(self):
        source = store_version(None, self.dataset, fixture_data(overlap=True), label="normal_workload")
        with self.assertRaisesMessage(TrainingError, "split boundaries overlap"):
            prepare(source, self.config, "normal_workload")
        source = store_version(None, self.dataset, fixture_data(), label="normal_workload")
        schema, parts, groups = prepare(source, self.config, "normal_workload")
        self.assertEqual(groups, [1, 1, 1])
        self.assertEqual(schema["metrics"], ["cpu_pct", "ram_pct"])
        self.assertEqual(parts[2].windows.shape[-2:], (4, 2))
        with self.assertRaisesMessage(TrainingError, "independent label"):
            prepare(source, self.config | {"label": "cpu_pct", "metrics": ["ram_pct"]}, "normal_workload")

    def test_forecast_uses_future_independent_events_and_session_end_censoring(self):
        frame = fixture_data()
        frame["outcome"] = "0"
        frame.loc[frame.groupby("session_id").cumcount().isin([13, 25]), "outcome"] = "1"
        source = store_version(None, self.dataset, frame, label="outcome")
        _, parts, groups = prepare(source, self.config | {"label": "outcome", "positive": "1", "horizon_seconds": 4}, "memory_degradation")
        self.assertEqual(groups, [1, 1, 1])
        self.assertEqual(int(parts[2].labels.sum()), 8)
        self.assertEqual(max(parts[2].lead_seconds[parts[2].labels == 1]), 4)

    @skipUnless(dependencies_ready("threshold") and dependencies_ready("lstm"), "Optional Phase 3 packages are not installed")
    def test_matched_replay_compares_the_five_alert_policies(self):
        from .replay import evaluate

        frame = fixture_data()
        frame["outcome"] = "0"
        frame.loc[frame.groupby("session_id").cumcount().isin([13, 25]), "outcome"] = "1"
        frame["normal_review"] = "normal"
        ml_data = store_version(None, self.dataset, frame, label="outcome")
        dl_data = store_version(None, self.dataset, frame, label="normal_review")
        ml = enqueue(self.owner, ml_data, algorithm="threshold", task="memory_degradation",
                     config=self.config | {"label": "outcome", "positive": "1", "horizon_seconds": 4})
        dl = enqueue(self.owner, dl_data, algorithm="lstm", task="normal_anomaly",
                     config=self.config | {"label": "normal_review", "positive": "normal", "epochs": 1})
        for job in (ml, dl):
            self.assertTrue(train_one(resource_check=False))
            job.refresh_from_db()
            self.assertEqual(job.state, "completed", job.error)
        report = evaluate(ml.model_version, dl.model_version)
        self.assertEqual(len(report["rows"]), 5)
        self.assertGreaterEqual(report["windows"], 12)

    @skipUnless(dependencies_ready("random_forest"), "Optional Phase 3 packages are not installed")
    def test_worker_registers_artifact_and_integrity_protects_deployment(self):
        source = store_version(None, self.dataset, fixture_data(), label="normal_workload")
        job = enqueue(self.owner, source, algorithm="random_forest", task="normal_workload", config=self.config)
        self.assertTrue(train_one(resource_check=False))
        job.refresh_from_db()
        self.assertEqual(job.state, "completed", job.error)
        model = job.model_version
        self.assertEqual(model.evaluation["independent_sessions"]["test"], 1)
        self.assertGreater(model.evaluation["test"]["windows"], 12)
        with self.assertRaises(TrainingError):
            deploy(self.owner, self.device, "ml", model)
        approve(self.owner, model)
        model.refresh_from_db()
        deploy(self.owner, self.device, "ml", model)
        self.assertEqual(self.device.intelligence.ml_model_id, model.pk)
        self.assertEqual(load_model(model)["algorithm"], "random_forest")
        with self.assertRaisesMessage(TrainingError, "content failed integrity"):
            verify_payload(model, b"invalid artifact")
        model.checksum = sha256(b"invalid artifact").hexdigest()
        with self.assertRaisesMessage(TrainingError, "metadata failed integrity"):
            verify_payload(model, b"invalid artifact")
        deploy(self.owner, self.device, "ml", None)
        deploy(self.owner, self.device, "ml", rollback=True)
        self.device.refresh_from_db()
        self.assertEqual(self.device.intelligence.ml_model_id, model.pk)

    @skipUnless(dependencies_ready("logistic_regression"), "Optional Phase 3 packages are not installed")
    def test_logistic_regression_baseline_trains_loads_and_explains(self):
        from .classifiers import contribution, scores
        from .data import latest_window
        from monitoring.models import TelemetryReading

        source = store_version(None, self.dataset, fixture_data(), label="normal_workload")
        job = enqueue(self.owner, source, algorithm="logistic_regression", task="normal_workload", config=self.config)
        self.assertTrue(train_one(resource_check=False))
        job.refresh_from_db()
        self.assertEqual(job.state, "completed", job.error)
        bundle = load_model(job.model_version)
        self.assertEqual(bundle["algorithm"], "logistic_regression")
        now = datetime(2025, 1, 2, tzinfo=timezone.utc)
        rows = [
            TelemetryReading(
                device=self.device, stream_id=job.pk, sequence=i + 1,
                observed_at=now + timedelta(seconds=i), schema_version=1,
                metrics={"cpu_pct": 15.0 + i * 2, "ram_pct": 22.0}, units={}, available=[],
            )
            for i in range(4)
        ]
        window, _ = latest_window(rows, job.model_version.feature_schema)
        self.assertEqual(len(scores(bundle, window)), 1)
        self.assertTrue(contribution(bundle, job.model_version.feature_schema, window))
