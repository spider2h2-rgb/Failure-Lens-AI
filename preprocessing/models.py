import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class PreprocessingJob(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Completed"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.ForeignKey("datasets.DatasetVersion", related_name="jobs", on_delete=models.CASCADE)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED, db_index=True)
    config = models.JSONField()
    fitted_config = models.JSONField(default=dict)
    report = models.JSONField(default=dict)
    feature_schema_version = models.PositiveSmallIntegerField(default=1)
    feature_descriptions = models.JSONField(default=dict)
    error = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    lease = models.UUIDField(null=True, editable=False)

    class Meta:
        ordering = ("-created_at",)
        constraints = [models.UniqueConstraint(
            fields=["version"], condition=Q(status__in=("queued", "running")), name="one_active_preprocessing_job",
        )]


class ProcessedArtifact(models.Model):
    job = models.OneToOneField(PreprocessingJob, related_name="artifact", on_delete=models.CASCADE)
    parquet_bytes = models.BinaryField()
    checksum = models.CharField(max_length=64)
