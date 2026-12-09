from datetime import timedelta
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from collector.schema import UNITS
from collector.transport import validate_origin
from config.asgi import application
from datasets.models import Dataset
from devices.credentials import issue, secret_for
from devices.models import DeviceRegistration

from .management.commands.monitoring_worker import prune, sweep
from .models import CollectionSession, PipelineEvent, TelemetryReading


def sample(sequence=1, *, observed=None, stream=None):
    metrics = {"cpu_pct": 24.5, "ram_pct": 46.1, "ram_available_bytes": 250_000_000}
    return {
        "stream_id": str(stream or uuid4()), "sequence": sequence,
        "observed_at": (observed or timezone.now()).isoformat(), "schema_version": 1,
        "metrics": metrics, "available": sorted(metrics), "units": {name: UNITS[name] for name in metrics},
    }


def registered(owner):
    device = DeviceRegistration(owner=owner, label="Test device")
    nonce = issue(device)
    device.save()
    return device, secret_for(device.pk, nonce)


@override_settings(LOCAL=True, ALLOWED_HOSTS=["localhost", "testserver"])
class MonitoringTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", "owner@example.test", "Example-Owner-123")
        self.outsider = User.objects.create_user("outsider", "outsider@example.test", "Example-Owner-123")
        self.admin = User.objects.create_user("operator", "operator@example.test", "Example-Owner-123", role="admin")
        self.device, self.token = registered(self.owner)
        self.gateway = APIClient()

    def send(self, *samples, token=None, address="127.0.0.1"):
        return self.gateway.post(reverse("collect_telemetry", args=[self.device.pk]), {"samples": list(samples)},
                                 format="json", HTTP_HOST="localhost", REMOTE_ADDR=address,
                                 HTTP_AUTHORIZATION=f"Bearer {self.token if token is None else token}")

    def test_invalid_credentials_transport_and_schema(self):
        self.assertEqual(self.send(sample(), token="0" * 64).status_code, 401)
        self.assertEqual(self.send(sample(), address="192.0.2.10").status_code, 403)
        malformed = sample()
        malformed["units"]["cpu_pct"] = "B"
        self.assertEqual(self.send(malformed).status_code, 422)
        self.assertEqual(self.send(sample(observed=timezone.now() - timedelta(days=5))).status_code, 422)
        self.assertEqual(TelemetryReading.objects.count(), 0)
        self.assertEqual(validate_origin("http://127.0.0.1:8000"), "http://127.0.0.1:8000")
        with self.assertRaises(ValueError):
            validate_origin("http://example.test")

    def test_heartbeat_dedup_offline_reconnect_and_rotation(self):
        reading = sample()
        self.assertEqual(self.send(reading).json()["accepted"], 1)
        self.assertEqual(self.send(reading).json()["duplicates"], 1)
        self.assertEqual(TelemetryReading.objects.count(), 1)
        self.device.refresh_from_db()
        self.assertEqual(self.device.connection_status, "Online")
        DeviceRegistration.objects.filter(pk=self.device.pk).update(
            last_seen_at=timezone.now() - timedelta(minutes=3)
        )
        sweep()
        self.device.refresh_from_db()
        self.assertEqual(self.device.connection_status, "Offline")
        self.assertEqual(PipelineEvent.objects.filter(stage="device.disconnected").count(), 1)
        self.assertEqual(self.send().status_code, 200)
        self.device.refresh_from_db()
        self.assertEqual(self.device.connection_status, "Online")
        self.assertEqual(PipelineEvent.objects.filter(stage="collector.authenticated").count(), 2)
        self.client.force_login(self.owner)
        route = reverse("dashboard:device_manage", args=[self.device.pk, "rotate"])
        rotated = self.client.post(route, follow=True).context["credential"]
        self.assertNotEqual(self.token, rotated)
        self.assertIsNone(self.client.get(reverse("dashboard:device", args=[self.device.pk])).context["credential"])
        self.assertEqual(self.send(sample()).status_code, 401)
        self.assertEqual(self.send(sample(), token=rotated).status_code, 200)
        self.client.post(reverse("dashboard:device_manage", args=[self.device.pk, "revoke"]))
        self.assertEqual(self.send(sample(), token=rotated).status_code, 401)

    def test_authorized_monitoring_export(self):
        self.assertEqual(self.send(sample()).status_code, 200)
        endpoint = reverse("device_snapshot", args=[self.device.pk])
        for account, expected in ((self.outsider, 404), (self.admin, 403)):
            self.client.force_login(account)
            self.assertEqual(self.client.get(endpoint).status_code, expected)
            self.assertEqual(self.client.get(reverse("dashboard:telemetry_export", args=[self.device.pk])).status_code, expected)
        self.client.force_login(self.owner)
        result = self.client.get(endpoint).json()
        self.assertEqual(result["metrics"]["cpu_pct"], 24.5)
        self.assertNotIn("cpu_temp_c", result["metrics"])
        page = self.client.get(reverse("dashboard:monitoring"), {"device": self.device.pk, "range": "15m"})
        self.assertContains(page, "Device telemetry")
        exported = self.client.get(reverse("dashboard:telemetry_export", args=[self.device.pk]))
        self.assertIn(b"24.5", b"".join(exported.streaming_content))
        self.assertNotIn(self.token, str(list(PipelineEvent.objects.values_list("preview", flat=True))))
        self.device.intake_requests = 40
        self.device.save(update_fields=["intake_requests"])
        self.assertEqual(self.send(sample()).status_code, 429)

    @override_settings(TELEMETRY_RETENTION_DAYS=1, PIPELINE_RETENTION_DAYS=1)
    def test_retention_pipeline_scope_and_collector_download(self):
        self.send(sample())
        self.assertTrue(PipelineEvent.objects.filter(owner=self.owner).exists())
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("monitoring_events")).json()["events"], [])
        self.client.force_login(self.owner)
        archive = self.client.get(reverse("dashboard:collector_download"))
        with ZipFile(BytesIO(b"".join(archive.streaming_content))) as zipped:
            self.assertIn("collector/__main__.py", zipped.namelist())
            self.assertIn("COLLECTOR.md", zipped.namelist())
            self.assertNotIn(".env", zipped.namelist())
        old = timezone.now() - timedelta(days=2)
        TelemetryReading.objects.update(received_at=old)
        PipelineEvent.objects.update(timestamp=old)
        prune()
        self.assertFalse(TelemetryReading.objects.exists())
        self.assertFalse(PipelineEvent.objects.exists())

    def test_capture_uses_only_recording_intervals_and_preserves_dataset(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reverse("dashboard:collection"), {
            "device": self.device.pk, "name": "Workload session", "workload": "idle",
        }).status_code, 302)
        session = CollectionSession.objects.get()
        self.assertEqual(self.send(sample()).status_code, 200)
        self.client.post(reverse("dashboard:capture_control", args=[session.pk, "pause"]))
        self.send(sample())
        self.client.post(reverse("dashboard:capture_control", args=[session.pk, "resume"]), {"workload": "recovery"})
        self.send(sample())
        self.client.post(reverse("dashboard:capture_control", args=[session.pk, "stop"]))
        self.client.post(reverse("dashboard:capture_control", args=[session.pk, "save"]))
        dataset = Dataset.objects.get()
        self.assertEqual(dataset.versions.get().record_count, 2)
        self.assertEqual(dataset.scope, "personal")
        self.client.post(reverse("dashboard:device_manage", args=[self.device.pk, "remove"]))
        self.assertFalse(TelemetryReading.objects.exists())
        self.assertTrue(Dataset.objects.filter(pk=dataset.pk, device__isnull=True).exists())


@override_settings(ALLOWED_HOSTS=["testserver"])
class TelemetrySocketTests(TransactionTestCase):
    def test_authorized_socket_pushes_new_readings(self):
        owner = User.objects.create_user("owner", "socket@example.test", "Example-Test-320")
        device, _ = registered(owner)
        self.client.force_login(owner)
        cookie = f"{settings.SESSION_COOKIE_NAME}={self.client.cookies[settings.SESSION_COOKIE_NAME].value}".encode()
        async_to_sync(self.verify)(device, cookie)

    async def verify(self, device, cookie):
        origin = (b"origin", b"http://testserver")
        uri = f"/ws/monitoring/{device.pk}/"
        anonymous = WebsocketCommunicator(application, uri, headers=[origin])
        connected, _ = await anonymous.connect()
        self.assertFalse(connected)
        socket = WebsocketCommunicator(application, uri, headers=[origin, (b"cookie", cookie)])
        connected, _ = await socket.connect()
        self.assertTrue(connected)
        try:
            initial = await socket.receive_json_from()
            self.assertEqual(initial["metrics"], {})
            await database_sync_to_async(TelemetryReading.objects.create)(device=device, **sample())
            pushed = await socket.receive_json_from(timeout=8)
            self.assertEqual(pushed["metrics"]["cpu_pct"], 24.5)
        finally:
            await socket.disconnect()
