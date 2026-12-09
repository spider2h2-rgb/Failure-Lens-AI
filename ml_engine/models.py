import uuid

from django.conf import settings
from django.db import models


class TrainingJob(models.Model):
    class Algorithm(models.TextChoices):
        XGBOOST = "xgboost", "XGBoost"
        RANDOM_FOREST = "random_forest", "Random Forest"
        LOGISTIC_REGRESSION = "logistic_regression", "Logistic Regression"
        THRESHOLD = "threshold", "Threshold baseline"
        LSTM = "lstm", "LSTM autoencoder"

    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    dataset_version = models.ForeignKey("datasets.DatasetVersion", on_delete=models.CASCADE)
    algorithm = models.CharField(max_length=20, choices=Algorithm)
    task = models.CharField(max_length=35)
    config = models.JSONField()
    state = models.CharField(max_length=12, choices=State, default=State.QUEUED, db_index=True)
    stage = models.CharField(max_length=40, default="Queued")
    progress = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=240, blank=True)
    lease = models.UUIDField(null=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["state", "created_at"])]


class ModelVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.OneToOneField(TrainingJob, on_delete=models.CASCADE, related_name="model_version")
    revision = models.PositiveIntegerField()
    feature_schema = models.JSONField()
    evaluation = models.JSONField()
    fit = models.JSONField(default=dict)
    duration_ms = models.FloatField()
    artifact_format = models.CharField(max_length=16)
    checksum = models.CharField(max_length=64)
    signature = models.CharField(max_length=64)
    approved_at = models.DateTimeField(null=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    live_compatible = models.BooleanField(default=False)

    class Meta:
        ordering = ("-created_at",)

    @property
    def display_name(self):
        return f"{self.job.get_algorithm_display()} · {self.job.task.replace('_', ' ')} · v{self.revision}"


class ModelArtifact(models.Model):
    version = models.OneToOneField(ModelVersion, on_delete=models.CASCADE, related_name="artifact")
    payload = models.BinaryField()
