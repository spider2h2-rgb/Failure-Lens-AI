import uuid

from django.db import models
from django.db.models import Q


class Incident(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey("devices.DeviceRegistration", on_delete=models.CASCADE, related_name="incidents")
    prediction = models.ForeignKey("decision_engine.Prediction", null=True, on_delete=models.SET_NULL)
    condition = models.CharField(max_length=120)
    severity = models.CharField(max_length=24)
    state = models.CharField(max_length=12, default="open")
    confirmed_abnormal = models.BooleanField(default=False)
    verified_cause = models.CharField(max_length=32, blank=True)
    cause_source = models.CharField(max_length=180, blank=True)
    occurrences = models.PositiveIntegerField(default=1)
    opened_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ("-last_seen_at",)
        constraints = [models.UniqueConstraint(
            fields=["device", "condition"], condition=Q(state="open"), name="unique_open_incident_condition",
        )]
