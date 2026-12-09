import uuid

from django.conf import settings
from django.db import models


class Dataset(models.Model):
    class Scope(models.TextChoices):
        PERSONAL = "personal", "Personal telemetry"
        PUBLIC = "public", "Public research source"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    device = models.ForeignKey("devices.DeviceRegistration", null=True, blank=True, on_delete=models.SET_NULL)
    name = models.CharField(max_length=120)
    scope = models.CharField(max_length=8, choices=Scope)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["owner", "scope", "-created_at"])]
        ordering = ("-created_at",)


class DatasetVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dataset = models.ForeignKey(Dataset, related_name="versions", on_delete=models.CASCADE)
    version = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    source_url = models.URLField(blank=True)
    source_license = models.CharField(max_length=160, blank=True)
    provenance = models.JSONField(default=dict, blank=True)
    record_count = models.PositiveIntegerField()
    schema = models.JSONField()
    available_features = models.JSONField()
    label_column = models.CharField(max_length=100, blank=True)
    quality = models.JSONField()
    preprocessing_status = models.CharField(max_length=12, default="pending")
    training_status = models.CharField(max_length=20, default="not_started")

    @property
    def quality_status(self):
        return "Issues identified" if self.quality["missing_cells"] or self.quality["duplicate_rows"] else "Checks passed"

    class Meta:
        ordering = ("-version",)
        constraints = [models.UniqueConstraint(fields=["dataset", "version"], name="dataset_version_unique")]


class RawArtifact(models.Model):
    version = models.OneToOneField(DatasetVersion, related_name="artifact", on_delete=models.CASCADE)
    original_bytes = models.BinaryField(blank=True, default=bytes)
    original_format = models.CharField(max_length=12)
    parquet_bytes = models.BinaryField()
    checksum = models.CharField(max_length=64)
