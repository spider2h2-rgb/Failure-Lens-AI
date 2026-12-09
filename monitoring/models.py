import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class TelemetryReading(models.Model):
    device = models.ForeignKey("devices.DeviceRegistration", related_name="readings", on_delete=models.CASCADE)
    stream_id = models.UUIDField()
    sequence = models.PositiveBigIntegerField()
    observed_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
    schema_version = models.PositiveSmallIntegerField()
    metrics = models.JSONField()
    available = models.JSONField()
    units = models.JSONField()

    class Meta:
        indexes = [models.Index(fields=["device", "-observed_at", "-id"])]
        constraints = [models.UniqueConstraint(fields=["device", "stream_id", "sequence"], name="telemetry_stream_sequence")]


class PipelineEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    correlation_id = models.UUIDField(db_index=True)
    parent_event_id = models.UUIDField(null=True, blank=True)
    device_id = models.UUIDField(null=True, blank=True)
    source = models.CharField(max_length=40)
    destination = models.CharField(max_length=40)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    stage = models.CharField(max_length=45)
    status = models.CharField(max_length=24, default="success")
    duration_ms = models.FloatField(default=0)
    model_version = models.CharField(max_length=80, blank=True, default="")
    preview = models.JSONField(default=dict)

    class Meta:
        ordering = ("-timestamp", "-pk")
        indexes = [
            models.Index(fields=["owner", "-timestamp"]),
            models.Index(fields=["owner", "device_id", "-timestamp"]),
            models.Index(fields=["owner", "correlation_id", "timestamp"]),
        ]


class CollectionSession(models.Model):
    class State(models.TextChoices):
        RUNNING = "running", "Running"
        PAUSED = "paused", "Paused"
        STOPPED = "stopped", "Stopped"

    device = models.ForeignKey("devices.DeviceRegistration", related_name="captures", on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    state = models.CharField(max_length=8, choices=State, default=State.RUNNING)
    created_at = models.DateTimeField(auto_now_add=True)
    stopped_at = models.DateTimeField(null=True, blank=True)
    dataset = models.OneToOneField("datasets.Dataset", null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ("-created_at",)
        constraints = [models.UniqueConstraint(
            fields=["device"], condition=Q(state__in=("running", "paused")), name="one_active_capture_per_device",
        )]


class CaptureSpan(models.Model):
    session = models.ForeignKey(CollectionSession, related_name="spans", on_delete=models.CASCADE)
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    workload = models.CharField(max_length=30)
    notes = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ("started_at",)
        indexes = [models.Index(fields=["session", "started_at"])]
