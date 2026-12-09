import uuid

from django.conf import settings
from django.db import models


class Investigation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    incident = models.OneToOneField("incidents.Incident", on_delete=models.CASCADE, related_name="investigation")
    status = models.CharField(max_length=16, default="queued", db_index=True)
    objective = models.CharField(max_length=200, blank=True)
    report = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    lease = models.UUIDField(null=True, editable=False)

    class Meta:
        ordering = ("-created_at",)


class AgentPreferences(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="agent_preferences")
    enabled = models.BooleanField(default=True)
    provider_summary = models.BooleanField(default=False)
    cooldown_seconds = models.PositiveSmallIntegerField(default=900)
