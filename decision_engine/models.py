from django.db import models


class DeviceIntelligence(models.Model):
    device = models.OneToOneField("devices.DeviceRegistration", on_delete=models.CASCADE, related_name="intelligence")
    ml_model = models.ForeignKey("ml_engine.ModelVersion", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    dl_model = models.ForeignKey("ml_engine.ModelVersion", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    previous_ml = models.ForeignKey("ml_engine.ModelVersion", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    previous_dl = models.ForeignKey("ml_engine.ModelVersion", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    interval_seconds = models.PositiveSmallIntegerField(default=30)
    dl_check_seconds = models.PositiveSmallIntegerField(default=300)
    critical_ram_floor_pct = models.FloatField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, db_index=True)
    last_observed_at = models.DateTimeField(null=True)
    last_dl_at = models.DateTimeField(null=True)
    anomaly_streak = models.PositiveSmallIntegerField(default=0)
    last_alert_at = models.DateTimeField(null=True)
    last_alert_state = models.CharField(max_length=24, blank=True)
    lease = models.UUIDField(null=True, editable=False)


class DeviceBaseline(models.Model):
    device = models.ForeignKey("devices.DeviceRegistration", on_delete=models.CASCADE, related_name="baselines")
    context = models.CharField(max_length=30)
    dataset_version = models.ForeignKey("datasets.DatasetVersion", on_delete=models.CASCADE)
    metrics = models.JSONField()
    observations = models.PositiveIntegerField()
    reviewed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["device", "context"], name="baseline_context_device")]


class Prediction(models.Model):
    device = models.ForeignKey("devices.DeviceRegistration", on_delete=models.CASCADE, related_name="predictions")
    observed_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    correlation_id = models.UUIDField(unique=True)
    state = models.CharField(max_length=24)
    condition = models.CharField(max_length=120)
    evidence = models.JSONField(default=list)
    probability = models.FloatField(null=True)
    confidence = models.CharField(max_length=45)
    horizon_seconds = models.PositiveIntegerField(null=True)
    ml_model = models.ForeignKey("ml_engine.ModelVersion", null=True, on_delete=models.SET_NULL, related_name="+")
    dl_model = models.ForeignKey("ml_engine.ModelVersion", null=True, on_delete=models.SET_NULL, related_name="+")
    attribution = models.JSONField(default=list)
    anomaly = models.JSONField(default=dict)
    ml_status = models.CharField(max_length=40)
    dl_status = models.CharField(max_length=40)
    agent_status = models.CharField(max_length=40, default="Not required")
    duration_ms = models.FloatField(default=0)
    end_to_end_ms = models.FloatField(default=0)
    recommendation = models.CharField(max_length=220, blank=True)
    predicted_positive = models.BooleanField(null=True)
    verified_outcome = models.BooleanField(null=True)
    verified_event_at = models.DateTimeField(null=True)
    outcome_reference = models.CharField(max_length=180, blank=True)
    outcome_reviewed_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [models.Index(fields=["device", "-created_at"])]
