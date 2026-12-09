import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class DeviceRegistration(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="devices", on_delete=models.CASCADE)
    label = models.CharField(max_length=80)
    platform = models.CharField(max_length=60, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    device_type = models.CharField(max_length=12, choices=(("laptop", "Laptop"), ("desktop", "Desktop"), ("server", "Server")), default="laptop")
    credential_digest = models.CharField(max_length=64, blank=True, editable=False)
    credential_revoked_at = models.DateTimeField(null=True, blank=True)
    interval_seconds = models.PositiveSmallIntegerField(default=5)
    reported_online = models.BooleanField(default=False)
    intake_window_at = models.DateTimeField(null=True, blank=True)
    intake_requests = models.PositiveSmallIntegerField(default=0)
    intake_samples = models.PositiveSmallIntegerField(default=0)

    def __str__(self):
        return self.label

    @property
    def timeout_seconds(self):
        return max(35, self.interval_seconds * 3)

    @property
    def connection_status(self):
        if self.credential_revoked_at:
            return "Revoked"
        if not self.credential_digest:
            return "Awaiting enrollment"
        if self.last_seen_at and self.last_seen_at >= timezone.now() - timedelta(seconds=self.timeout_seconds):
            return "Online"
        return "Offline"

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["owner", "-created_at"])]

