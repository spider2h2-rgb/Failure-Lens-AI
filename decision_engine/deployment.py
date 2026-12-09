from django.db import transaction
from django.utils import timezone

from collector.schema import METRICS, valid_metric
from datasets.artifacts import read_parquet
from monitoring.events import emit

from ml_engine.artifacts import verify_payload
from ml_engine.specs import TrainingError
from ml_engine.training import visible_models

from .models import DeviceBaseline, DeviceIntelligence


@transaction.atomic
def approve(user, version):
    model = visible_models(user).select_for_update().filter(pk=version.pk).first()
    if model is None or model.job.state != "completed" or not model.evaluation.get("test"):
        raise TrainingError("Select an evaluated version in your workspace.")
    verify_payload(model, bytes(model.artifact.payload))
    model.approved_by, model.approved_at = user, timezone.now()
    model.save(update_fields=["approved_by", "approved_at"])
    emit(user.pk, "Reviewer", "Model registry", "model.approved", correlation_id=model.pk, version=model.revision)


def compatible_with(model, device):
    return bool(
        model and model.approved_at and model.live_compatible
        and model.job.dataset_version.dataset.device_id == device.pk
        and model.job.dataset_version.dataset.owner_id == device.owner_id
    )


@transaction.atomic
def deploy(user, device, layer, model=None, *, rollback=False):
    if user.pk != device.owner_id or user.role != "user":
        raise TrainingError("Only the device owner may deploy or roll back a compatible model.")
    if layer not in {"ml", "dl"}:
        raise TrainingError("Select the ML or DL deployment slot.")
    profile, _ = DeviceIntelligence.objects.select_for_update().get_or_create(device=device)
    active, previous = f"{layer}_model", f"previous_{layer}"
    target = getattr(profile, previous) if rollback else model
    if rollback and target is None:
        raise TrainingError("There is no previous version for this slot.")
    if target is not None:
        if not compatible_with(target, device) or (target.job.algorithm == "lstm") != (layer == "dl"):
            raise TrainingError("Select an approved model trained for this device and slot.")
        verify_payload(target, bytes(target.artifact.payload))
    if target != getattr(profile, active):
        setattr(profile, previous, getattr(profile, active))
        setattr(profile, active, target)
        profile.due_at, profile.last_observed_at, profile.lease = timezone.now(), None, None
        profile.last_dl_at, profile.anomaly_streak = None, 0
        profile.save()
        emit(user.pk, "Device owner", "Inference worker", "model.rolled_back" if rollback else "model.deployed",
             device_id=device.pk, version=target.revision if target else None)


def calibrate_baseline(user, device, session, version, context):
    if (
        user.pk != device.owner_id or user.role != "user" or session.device_id != device.pk
        or session.state != "stopped" or session.dataset_id != version.dataset_id
        or not session.spans.filter(workload=context).exists()
    ):
        raise TrainingError("Choose a stopped, owned recording and its saved dataset.")
    end = session.stopped_at or timezone.now()
    if device.incidents.filter(confirmed_abnormal=True, opened_at__lte=end, last_seen_at__gte=session.created_at).exists():
        raise TrainingError("Confirmed abnormal incidents overlap this recording.")
    frame = read_parquet(version.artifact.parquet_bytes)
    if "workload_context" not in frame:
        raise TrainingError("The dataset does not describe reviewed workload intervals.")
    frame = frame[frame["workload_context"] == context]
    if len(frame) < 20:
        raise TrainingError("Record at least 20 normal samples in this workload.")
    bounds = {}
    for name in set(frame.columns) & METRICS.keys():
        observed = [float(item) for item in frame[name].dropna() if valid_metric(name, item)]
        if len(observed) >= 20:
            import numpy as np

            q05, q95 = np.quantile(observed, [.05, .95])
            if q95 > q05:
                bounds[name] = [float(q05), float(q95)]
    if not bounds:
        raise TrainingError("The recording has insufficient varying measurements for a baseline.")
    with transaction.atomic():
        DeviceBaseline.objects.update_or_create(device=device, context=context, defaults={
            "dataset_version": version, "metrics": bounds, "observations": len(frame),
        })
        emit(user.pk, "Device owner", "Baseline registry", "baseline.reviewed", device_id=device.pk, rows=len(frame))
