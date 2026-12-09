import uuid

from django.conf import settings
from django.db import models


class ActionProposal(models.Model):
    class Kind(models.TextChoices):
        INTERVAL = "interval", "Adjust sampling frequency"
        NOTICE = "notice", "Send workspace notification"
        VERIFY = "verify", "Begin recovery verification"
        RESTART_SERVICE = "restart_service", "Restart approved service"
        STOP_TEST_PROCESS = "stop_test_process", "Stop approved test process"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey("devices.DeviceRegistration", on_delete=models.CASCADE, related_name="action_proposals")
    investigation = models.ForeignKey("ai_agent.Investigation", null=True, blank=True, on_delete=models.SET_NULL)
    kind = models.CharField(max_length=24, choices=Kind)
    parameters = models.JSONField(default=dict)
    reason = models.CharField(max_length=240)
    benefit = models.CharField(max_length=200)
    risk = models.CharField(max_length=240)
    evidence = models.JSONField(default=dict)
    status = models.CharField(max_length=16, default="proposed", db_index=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True)
    executed_at = models.DateTimeField(null=True)
    expires_at = models.DateTimeField(null=True)
    result = models.JSONField(default=dict)
    verification = models.JSONField(default=dict)
    verification_due_at = models.DateTimeField(null=True, db_index=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["device", "status"])]


class CollectorGrant(models.Model):
    device = models.ForeignKey("devices.DeviceRegistration", on_delete=models.CASCADE, related_name="collector_grants")
    grant_id = models.UUIDField()
    kind = models.CharField(max_length=24)
    label = models.CharField(max_length=90)
    fingerprint = models.CharField(max_length=64)
    last_seen_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["device", "grant_id"], name="unique_collector_action_grant")]
