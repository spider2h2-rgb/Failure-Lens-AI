from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from ai_agent.models import AgentPreferences, Investigation
from ai_agent.worker import investigate_one
from devices.credentials import issue, secret_for
from devices.models import DeviceRegistration
from incidents.models import Incident
from monitoring.models import TelemetryReading

from .models import ActionProposal, CollectorGrant
from .services import ActionError, decide_action, propose


@override_settings(LOCAL=True, ALLOWED_HOSTS=["localhost", "testserver"])
class ApprovalTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("action_owner", "action@example.test", "Action-Example-482")
        self.outsider = User.objects.create_user("other_action", "elsewhere@example.test", "Action-Example-482")
        self.device = DeviceRegistration(owner=self.owner, label="Action fixture")
        nonce = issue(self.device)
        self.device.save()
        self.token = secret_for(self.device.pk, nonce)

    def test_interval_requires_owner_review(self):
        proposal = propose(self.device, "interval", {"seconds": 20})
        self.device.refresh_from_db()
        self.assertEqual(self.device.interval_seconds, 5)
        with self.assertRaises(ActionError):
            decide_action(self.outsider, proposal.pk, True)
        decide_action(self.owner, proposal.pk, True)
        self.device.refresh_from_db()
        self.assertEqual(self.device.interval_seconds, 20)
        with self.assertRaises(ActionError):
            decide_action(self.owner, proposal.pk, True)

    def test_authenticated_collector_dispatch_is_bound_to_matching_grant(self):
        api = APIClient()
        url = reverse("collector_actions", args=[self.device.pk])
        grant = {"id": str(uuid4()), "kind": "stop_test_process", "label": "python.exe (test PID)", "fingerprint": "a" * 64}

        def poll(capability, receipts=()):
            CollectorGrant.objects.filter(device=self.device).update(last_seen_at=timezone.now() - timedelta(seconds=3))
            return api.post(url, {"capabilities": [capability], "receipts": list(receipts)}, format="json",
                            HTTP_HOST="localhost", HTTP_AUTHORIZATION=f"Bearer {self.token}").json()

        self.assertIsNone(poll(grant)["command"])
        proposal = propose(self.device, grant["kind"], {"grant": grant["id"]})
        self.assertIsNone(poll(grant)["command"])
        decide_action(self.owner, proposal.pk, True)
        self.assertIsNone(poll(grant | {"fingerprint": "b" * 64})["command"])
        self.assertEqual(poll(grant)["command"]["id"], str(proposal.pk))
        self.assertIsNone(poll(grant, [{"id": str(proposal.pk), "status": "executed"}])["command"])
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "executed")

    @patch("ai_agent.investigation.summarize", return_value=("", "Provider unavailable"))
    def test_single_agent_uses_only_owned_evidence_and_falls_back(self, summary):
        foreign = DeviceRegistration.objects.create(owner=self.outsider, label="Hidden device")
        TelemetryReading.objects.create(
            device=foreign, stream_id=uuid4(), sequence=1, observed_at=timezone.now(), schema_version=1,
            metrics={"processes": [{"name": "private_process"}]}, units={}, available=[],
        )
        AgentPreferences.objects.create(user=self.owner, provider_summary=True)
        incident = Incident.objects.create(device=self.device, condition="Memory evidence", severity="Observe")
        investigation = Investigation.objects.create(incident=incident)
        self.assertTrue(investigate_one())
        investigation.refresh_from_db()
        self.assertEqual(investigation.status, "completed")
        self.assertEqual(investigation.report["confidence"], "Uncertain")
        self.assertEqual(investigation.report["provider"], "Provider unavailable")
        self.assertNotIn("private_process", str(investigation.report))
        self.assertTrue(ActionProposal.objects.filter(investigation=investigation, status="proposed").exists())
        summary.assert_called_once()

    def test_rejected_action_cannot_execute_or_redecide(self):
        proposal = propose(self.device, "interval", {"seconds": 15})
        decide_action(self.owner, proposal.pk, False)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "rejected")
        self.device.refresh_from_db()
        self.assertEqual(self.device.interval_seconds, 5)
        with self.assertRaises(ActionError):
            decide_action(self.owner, proposal.pk, True)
