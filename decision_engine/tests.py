from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from ai_agent.models import Investigation
from devices.models import DeviceRegistration
from devices.credentials import issue
from ml_engine.training import dependencies_ready
from monitoring.models import TelemetryReading
from notifications.models import Notification

from .inference import evaluate_one
from .models import DeviceIntelligence, Prediction
from .policy import Evidence, decide, request_dl


class AdaptiveTests(TestCase):
    def test_escalation_uses_independent_checks_and_never_treats_workload_as_failure(self):
        healthy = Evidence(available=True, calibrated=True, margin=.4)
        self.assertFalse(request_dl(healthy))
        self.assertTrue(request_dl(healthy, due=True))
        self.assertEqual(decide(healthy, streak=0)[0], "Healthy")
        self.assertEqual(decide(Evidence(available=True, positive=True, calibrated=True, margin=.8, workload_only=True), streak=0)[0], "Observe")
        self.assertEqual(decide(Evidence(unusual=True), streak=2)[0], "Investigation Required")
        self.assertEqual(decide(Evidence(temporal_available=True), streak=0)[0], "Observe")
        self.assertEqual(decide(Evidence(stale=True, physical_critical=True), streak=3)[0], "Insufficient Data")

    def test_critical_alert_is_immediate_deduplicated_and_disconnection_is_explicit(self):
        user = User.objects.create_user("critical", "critical@example.test", "Critical-Example-251")
        now = timezone.now()
        device = DeviceRegistration(owner=user, label="Critical test fixture", last_seen_at=now)
        issue(device)
        device.save()
        profile = DeviceIntelligence.objects.create(device=device, critical_ram_floor_pct=2)
        stream = uuid4()
        for sequence in range(1, 3):
            TelemetryReading.objects.create(
                device=device, stream_id=stream, sequence=sequence, observed_at=now - timedelta(seconds=3 - sequence),
                schema_version=1, metrics={"ram_total_bytes": 1024, "ram_available_bytes": 10}, units={}, available=[],
            )
        evaluate_one()
        study = Prediction.objects.get(device=device)
        self.assertEqual(study.state, "Critical")
        self.assertIsNone(study.probability)
        self.assertEqual(Notification.objects.filter(recipient=user).count(), 1)
        self.assertEqual(Investigation.objects.filter(incident__device=device).count(), 1)
        TelemetryReading.objects.create(
            device=device, stream_id=stream, sequence=3, observed_at=now,
            schema_version=1, metrics={"ram_total_bytes": 1024, "ram_available_bytes": 10}, units={}, available=[],
        )
        DeviceIntelligence.objects.filter(pk=profile.pk).update(due_at=now)
        evaluate_one()
        self.assertEqual(Notification.objects.filter(recipient=user).count(), 1)
        DeviceRegistration.objects.filter(pk=device.pk).update(last_seen_at=now - timedelta(minutes=10))
        DeviceIntelligence.objects.filter(pk=profile.pk).update(due_at=now)
        evaluate_one()
        self.assertEqual(Prediction.objects.filter(device=device).first().state, "Insufficient Data")

    @skipUnless(dependencies_ready("random_forest") and dependencies_ready("lstm"), "Optional Phase 3 packages are not installed")
    def test_dl_skipped_event_when_healthy_ml_and_not_due(self):
        from datasets.models import Dataset
        from datasets.services import store_version
        from ml_engine.specs import config_for
        from ml_engine.tests import fixture_data
        from ml_engine.training import enqueue, train_one
        from monitoring.models import PipelineEvent
        from .deployment import approve, deploy

        user = User.objects.create_user("skip_owner", "skip@example.test", "Skip-Example-251")
        now = timezone.now()
        device = DeviceRegistration(owner=user, label="Skip DL device", last_seen_at=now)
        issue(device)
        device.save()
        ds = Dataset.objects.create(owner=user, device=device, name="Skip fixture", scope="personal")
        frame = fixture_data()
        frame["normal_review"] = "normal"
        v_ml = store_version(None, ds, frame, label="normal_workload")
        v_dl = store_version(None, ds, frame, label="normal_review")
        cfg = config_for({
            "positive": "high", "metrics": ["cpu_pct", "ram_pct"], "cadence_seconds": 1, "gap_seconds": 2,
            "label": "normal_workload", "horizon_seconds": 0, "window": 4, "verified": True, "trees": 12, "epochs": 1,
        })
        ml_job = enqueue(user, v_ml, algorithm="random_forest", task="normal_workload", config=cfg)
        self.assertTrue(train_one(resource_check=False))
        dl_job = enqueue(user, v_dl, algorithm="lstm", task="normal_anomaly", config=cfg | {"label": "normal_review", "positive": "normal"})
        self.assertTrue(train_one(resource_check=False))
        ml_job.refresh_from_db()
        dl_job.refresh_from_db()
        approve(user, ml_job.model_version)
        approve(user, dl_job.model_version)
        ml_job.model_version.refresh_from_db()
        dl_job.model_version.refresh_from_db()
        deploy(user, device, "ml", ml_job.model_version)
        deploy(user, device, "dl", dl_job.model_version)
        fresh = timezone.now()
        DeviceRegistration.objects.filter(pk=device.pk).update(last_seen_at=fresh, reported_online=True)
        DeviceIntelligence.objects.filter(device=device).update(last_dl_at=fresh, dl_check_seconds=3600)
        stream = uuid4()
        for seq in range(1, 5):
            TelemetryReading.objects.create(
                device=device, stream_id=stream, sequence=seq, observed_at=fresh - timedelta(seconds=5 - seq),
                schema_version=1, metrics={"cpu_pct": 11.0, "ram_pct": 21.0}, units={}, available=[],
            )
        self.assertTrue(evaluate_one())
        pred = Prediction.objects.filter(device=device).first()
        self.assertEqual(pred.ml_status, "Computed")
        self.assertEqual(pred.dl_status, "Skipped")
        self.assertTrue(PipelineEvent.objects.filter(owner=user, stage="dl.skipped", status="skipped").exists())

    def test_ollama_provider_defers_under_memory_pressure(self):
        from ai_agent.providers import summarize

        class LowMem:
            available = 256 * 1024 * 1024
            percent = 96.0

        with patch.dict("os.environ", {
            "FAILURELENS_AI_PROVIDER": "ollama",
            "FAILURELENS_AI_URL": "http://127.0.0.1:11434",
            "FAILURELENS_AI_MODEL": "llama3.2",
        }):
            with patch("ai_agent.providers.psutil.virtual_memory", return_value=LowMem()):
                text, status = summarize({"cause": "unknown"})
                self.assertEqual(text, "")
                self.assertIn("Deferred", status)
