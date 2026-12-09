from uuid import uuid4

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.test import TransactionTestCase, override_settings

from accounts.models import User
from audit.models import AuditLog
from config.asgi import application


@override_settings(ALLOWED_HOSTS=["testserver"])
class ActivityFeedTests(TransactionTestCase):
    def test_http_and_websocket_only_return_current_users_events(self):
        password = "Activity-test-password-892"
        user = User.objects.create_user("viewer", "viewer@example.test", password)
        outsider = User.objects.create_user("outsider", "outside@example.test", password)
        private = AuditLog.objects.create(actor=outsider, event="dashboard.opened", status="success", request_id=uuid4())
        self.assertEqual(self.client.get("/api/v1/activity/").status_code, 403)
        response = self.client.post("/accounts/login/", {"identifier": user.email, "password": password})
        sign_in_id = response["X-Request-ID"]
        self.client.get("/dashboard/user/")
        feed = self.client.get("/api/v1/activity/").json()["events"]
        self.assertEqual(len(feed), 2)
        self.assertIn(sign_in_id, [event["request_id"] for event in feed])
        self.assertNotIn(str(private.request_id), [event["request_id"] for event in feed])
        cookie = f"{settings.SESSION_COOKIE_NAME}={self.client.cookies[settings.SESSION_COOKIE_NAME].value}".encode()
        async_to_sync(self.verify_socket)(cookie, sign_in_id)

    async def verify_socket(self, cookie, request_id):
        origin = (b"origin", b"http://testserver")
        anonymous = WebsocketCommunicator(application, "/ws/activity/", headers=[origin])
        connected, _ = await anonymous.connect()
        self.assertFalse(connected)
        forbidden = WebsocketCommunicator(application, "/ws/activity/", headers=[
            (b"origin", b"https://foreign.example"), (b"cookie", cookie),
        ])
        connected, _ = await forbidden.connect()
        self.assertFalse(connected)
        socket = WebsocketCommunicator(application, "/ws/activity/", headers=[origin, (b"cookie", cookie)])
        connected, _ = await socket.connect()
        self.assertTrue(connected)
        try:
            payload = await socket.receive_json_from()
            self.assertEqual(payload["event"], "activity.snapshot")
            self.assertIn(request_id, [event["request_id"] for event in payload["events"]])
            await socket.send_json_to({"event": "activity.refresh", "user_id": 999})
            self.assertEqual(await socket.receive_json_from(), payload)
        finally:
            await socket.disconnect()


@override_settings(ALLOWED_HOSTS=["testserver"])
class PipelineVisualizationTests(TransactionTestCase):
    def test_pipeline_api_export_and_websocket_isolation(self):
        from devices.models import DeviceRegistration
        from monitoring.events import emit

        password = "Pipeline-test-password-892"
        owner = User.objects.create_user("pipe_owner", "pipeowner@example.test", password)
        outsider = User.objects.create_user("pipe_outsider", "pipeoutsider@example.test", password)
        admin = User.objects.create_user("pipe_admin", "pipeadmin@example.test", password, role="admin")
        device = DeviceRegistration.objects.create(owner=owner, label="Owner Laptop")
        foreign_device = DeviceRegistration.objects.create(owner=outsider, label="Outsider Laptop")

        corr = uuid4()
        ev1 = emit(owner.pk, "ML", "Confidence", "ml.predicted", device_id=device.pk, correlation_id=corr,
                   model_version="XGBoost v1", probability=0.12, status="success")
        emit(outsider.pk, "ML", "Confidence", "ml.predicted", device_id=foreign_device.pk,
             correlation_id=uuid4(), model_version="SecretModel", error_code="private_secret")

        self.assertEqual(self.client.get("/api/v1/pipeline/events/").status_code, 403)
        self.client.force_login(admin)
        self.assertEqual(self.client.get(f"/api/v1/pipeline/events/?device={device.pk}").status_code, 403)

        self.client.force_login(owner)
        self.assertEqual(self.client.get(f"/api/v1/pipeline/events/?device={foreign_device.pk}").status_code, 404)

        resp = self.client.get(f"/api/v1/pipeline/events/?device={device.pk}&correlation_id={corr}")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["events"]), 1)
        self.assertEqual(data["events"][0]["id"], str(ev1.id))
        self.assertEqual(data["events"][0]["model_version"], "XGBoost v1")

        export_resp = self.client.get(f"/api/v1/pipeline/export/?device={device.pk}")
        self.assertEqual(export_resp.status_code, 200)
        self.assertNotIn(b"SecretModel", export_resp.content)

        cookie = f"{settings.SESSION_COOKIE_NAME}={self.client.cookies[settings.SESSION_COOKIE_NAME].value}".encode()
        async_to_sync(self.verify_pipeline_socket)(cookie, owner, device, foreign_device, str(ev1.id))

    async def verify_pipeline_socket(self, cookie, owner, device, foreign_device, expected_id):
        from monitoring.events import emit

        origin = (b"origin", b"http://testserver")
        anon = WebsocketCommunicator(application, "/ws/pipeline/", headers=[origin])
        connected, _ = await anon.connect()
        self.assertFalse(connected)

        forbidden = WebsocketCommunicator(
            application, f"/ws/pipeline/?device={foreign_device.pk}", headers=[origin, (b"cookie", cookie)],
        )
        connected, _ = await forbidden.connect()
        self.assertFalse(connected)

        socket = WebsocketCommunicator(
            application, f"/ws/pipeline/?device={device.pk}", headers=[origin, (b"cookie", cookie)],
        )
        connected, _ = await socket.connect()
        self.assertTrue(connected)
        try:
            snap = await socket.receive_json_from()
            self.assertEqual(snap["event"], "pipeline.snapshot")
            self.assertIn(expected_id, [e["id"] for e in snap["events"]])
            ev2 = await database_sync_to_async(emit)(
                owner.pk, "Confidence", "Decision engine", "dl.skipped",
                device_id=device.pk, status="skipped", skipped=True,
            )
            batch = await socket.receive_json_from(timeout=5)
            self.assertEqual(batch["event"], "pipeline.batch")
            self.assertIn(str(ev2.id), [e["id"] for e in batch["events"]])
        finally:
            await socket.disconnect()
