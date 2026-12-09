import uuid
from dataclasses import replace
from datetime import timedelta
from time import perf_counter

import numpy as np
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from devices.credentials import enabled_enrollments
from monitoring.events import emit
from monitoring.models import CaptureSpan

from ml_engine.artifacts import load_model
from ml_engine.data import latest_window
from ml_engine.specs import TrainingError
from ml_engine.training import dependencies_ready

from .deployment import compatible_with
from .models import DeviceIntelligence, Prediction
from .policy import Evidence, decide, request_dl


@transaction.atomic
def claim():
    now = timezone.now()
    profile = (
        DeviceIntelligence.objects.select_for_update()
        .filter(device__in=enabled_enrollments())
        .filter(Q(ml_model__isnull=False) | Q(dl_model__isnull=False) | Q(critical_ram_floor_pct__isnull=False))
        .filter(Q(due_at__isnull=True) | Q(due_at__lte=now))
        .select_related("device").order_by("due_at", "pk").first()
    )
    if profile is None:
        return None
    profile.lease = uuid.uuid4()
    profile.due_at = now + timedelta(seconds=max(15, profile.interval_seconds))
    profile.save(update_fields=["lease", "due_at"])
    return profile


def _diagnostic(profile, name, **kwargs):
    return emit(profile.device.owner_id, "Inference worker", "Decision engine", name,
                device_id=profile.device_id, correlation_id=profile.lease, **kwargs)


def infer(profile, now):
    device = profile.device
    last = device.readings.order_by("-observed_at", "-pk").first()
    if last is None:
        return None
    stale = device.connection_status != "Online" or now - last.observed_at > timedelta(seconds=device.timeout_seconds)
    if profile.last_observed_at and profile.last_observed_at >= last.observed_at:
        prior = device.predictions.first()
        if not stale or prior is None or prior.state == "Insufficient Data":
            return None
    started = perf_counter()
    matching_context = (
        CaptureSpan.objects.filter(session__device=device, started_at__lte=last.observed_at)
        .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=last.observed_at))
        .order_by("-started_at").values_list("workload", flat=True).first()
    )
    baseline = device.baselines.filter(context=matching_context or "").first()
    ml, dl = profile.ml_model, profile.dl_model
    window_size = max([3, *(m.feature_schema["window"] for m in (ml, dl) if m)])
    readings = list(device.readings.order_by("-observed_at", "-pk")[:window_size])[::-1]
    signal = Evidence(stale=stale)
    facts, attribution, anomaly = [], [], {}
    ml_status, dl_status = "Unavailable", "Unavailable"
    probability, horizon = None, None
    certainty = "Insufficient evidence"
    condition = "Device assessment"
    sustained_floor = False
    last_event_id = None
    if not stale:
        if baseline:
            comparisons = {
                name: [row.metrics[name] for row in readings[-3:] if name in row.metrics]
                for name in baseline.metrics
            }
            deviates = [
                name for name, values in comparisons.items() if len(values) == 3 and (
                    max(values) < baseline.metrics[name][0] or min(values) > baseline.metrics[name][1]
                )
            ]
            signal = replace(signal, drift=len(deviates) >= 2)
            if deviates:
                facts.append("Reviewed baseline deviation: " + ", ".join(deviates[:4]) + ".")
        if profile.critical_ram_floor_pct is not None and len(readings) >= 2:
            last_pair = readings[-2:]
            sustained_floor = (
                0 < (last_pair[-1].observed_at - last_pair[0].observed_at).total_seconds() <= device.timeout_seconds
                and all(
                    row.metrics.get("ram_total_bytes", 0) > 0 and "ram_available_bytes" in row.metrics
                    and row.metrics["ram_available_bytes"] / row.metrics["ram_total_bytes"] * 100 <= profile.critical_ram_floor_pct
                    for row in last_pair
                )
            )
            signal = replace(signal, physical_critical=sustained_floor)
            if sustained_floor:
                condition = "Critical available memory"
        if compatible_with(ml, device) and dependencies_ready(ml.job.algorithm):
            try:
                from ml_engine.classifiers import contribution, scores

                started_ml = perf_counter()
                window, _ = latest_window(readings[-ml.feature_schema["window"]:], ml.feature_schema)
                bundle = load_model(ml)
                score = float(scores(bundle, window)[0])
                if not np.isfinite(score):
                    raise TrainingError("Prediction is not finite.")
                cutoff = ml.evaluation["decision_threshold"]
                calibrated = ml.evaluation["calibrated"]
                margin = abs(score - cutoff)
                workload = ml.job.task == "normal_workload"
                signal = replace(signal, available=True, positive=score >= cutoff, calibrated=calibrated,
                                 margin=margin, workload_only=workload)
                probability = score if calibrated else None
                certainty = ("Near validation boundary" if margin < .15 else "Away from validation boundary") if calibrated else "Uncalibrated score"
                horizon = 0 if workload else ml.job.config["horizon_seconds"]
                if not sustained_floor:
                    condition = (f"Workload class: {ml.job.config['positive']}" if signal.positive else "Other reviewed workload") if workload else (
                        ml.job.task.replace("_", " ").capitalize() if signal.positive else "Below the model's risk threshold"
                    )
                attribution = contribution(bundle, ml.feature_schema, window)
                ml_status = "Computed"
                ml_duration_ms = (perf_counter() - started_ml) * 1000
                ml_ev = _diagnostic(
                    profile, "ml.predicted", version=ml.revision, model_version=ml.display_name,
                    duration_ms=ml_duration_ms, condition=condition, probability=probability,
                    horizon_seconds=horizon, ml_status=ml_status,
                )
                conf_ev = _diagnostic(
                    profile, "confidence.evaluated", parent_event_id=ml_ev.id,
                    model_version=ml.display_name,
                    status="calibrated" if calibrated else "uncalibrated",
                    confidence=certainty, probability=probability,
                )
                last_event_id = conf_ev.id
            except (TrainingError, ValueError, KeyError, ImportError, RuntimeError, OSError):
                ml_status = "Insufficient compatible data"
        due = not profile.last_dl_at or now - profile.last_dl_at >= timedelta(seconds=profile.dl_check_seconds)
        if compatible_with(dl, device) and dependencies_ready("lstm"):
            if request_dl(signal, due=due, critical=sustained_floor):
                dl_act_ev = _diagnostic(
                    profile, "dl.activated", parent_event_id=last_event_id,
                    version=dl.revision, model_version=dl.display_name,
                )
                last_event_id = dl_act_ev.id
                try:
                    from dl_engine.autoencoder import analyze

                    window, times = latest_window(readings[-dl.feature_schema["window"]:], dl.feature_schema)
                    started_dl = perf_counter()
                    anomaly = analyze(load_model(dl), window, dl.fit, dl.feature_schema["metrics"])
                    anomaly["window_start"] = readings[-len(times)].observed_at.isoformat()
                    anomaly["window_end"] = last.observed_at.isoformat()
                    anomaly["duration_ms"] = (perf_counter() - started_dl) * 1000
                    signal = replace(signal, unusual=anomaly["unusual"], temporal_available=True)
                    dl_status = "Computed"
                    dl_inf_ev = _diagnostic(
                        profile, "dl.inferred", parent_event_id=last_event_id,
                        version=dl.revision, model_version=dl.display_name,
                        duration_ms=anomaly["duration_ms"],
                        anomaly_score=anomaly["score"],
                        reconstruction_error=anomaly["reconstruction_error"],
                        affected_metrics=[item["metric"] for item in anomaly.get("affected_metrics", [])],
                    )
                    last_event_id = dl_inf_ev.id
                    if anomaly["unusual"]:
                        anom_ev = _diagnostic(
                            profile, "temporal.anomaly", parent_event_id=last_event_id,
                            model_version=dl.display_name, status="observed",
                            anomaly_score=anomaly["score"],
                            reconstruction_error=anomaly["reconstruction_error"],
                            affected_metrics=[item["metric"] for item in anomaly.get("affected_metrics", [])],
                        )
                        last_event_id = anom_ev.id
                except (TrainingError, ValueError, KeyError, ImportError, RuntimeError, OSError):
                    dl_status = "Insufficient compatible data"
            else:
                dl_status = "Skipped"
                skip_ev = _diagnostic(
                    profile, "dl.skipped", parent_event_id=last_event_id,
                    model_version=dl.display_name, status="skipped",
                    skipped=True, dl_status="Skipped",
                    reason="ML calibrated and within healthy margin",
                )
                last_event_id = skip_ev.id
        if anomaly and anomaly["unusual"] and not sustained_floor and not signal.positive:
            condition = "Unusual temporal reconstruction"
    streak = min(50, profile.anomaly_streak + 1) if anomaly.get("unusual") else (
        profile.anomaly_streak if dl_status == "Skipped" and not stale else 0
    )
    state, reasons = decide(signal, streak=streak)
    if stale:
        ml_status = dl_status = "Skipped: stale data"
    recommendation = {
        "Critical": "Check available memory and reduce the current workload if appropriate.",
        "High Risk": "Review the underlying measurements and the investigation evidence.",
        "Investigation Required": "Compare affected metrics and workload context before intervening.",
        "Suspicious": "Observe the next samples and review the affected metrics.",
    }.get(state, "Continue monitoring.")
    return ({
        "device": device, "observed_at": last.observed_at, "correlation_id": profile.lease,
        "state": state, "condition": condition, "evidence": facts + reasons, "probability": probability,
        "confidence": certainty, "horizon_seconds": horizon, "ml_model": ml if ml_status == "Computed" else None,
        "dl_model": dl if dl_status == "Computed" else None, "attribution": attribution, "anomaly": anomaly,
        "ml_status": ml_status, "dl_status": dl_status, "duration_ms": (perf_counter() - started) * 1000,
        "end_to_end_ms": max(0., (timezone.now() - last.observed_at).total_seconds() * 1000),
        "recommendation": recommendation,
        "predicted_positive": signal.positive if signal.available and not signal.workload_only else None,
    }, streak, last_event_id)


def evaluate_one():
    profile = claim()
    if profile is None:
        return False
    result = infer(profile, timezone.now())
    if result is None:
        return True
    fields, streak, last_event_id = result
    with transaction.atomic():
        current = DeviceIntelligence.objects.select_for_update().filter(pk=profile.pk, lease=profile.lease).first()
        if current is None:
            return True
        prediction = Prediction.objects.create(**fields)
        current.last_observed_at, current.anomaly_streak = prediction.observed_at, streak
        if prediction.dl_status == "Computed":
            current.last_dl_at = timezone.now()
        from incidents.services import escalate

        escalate(current, prediction)
        current.save(update_fields=["last_observed_at", "anomaly_streak", "last_dl_at", "last_alert_at", "last_alert_state"])
        _diagnostic(
            profile, "adaptive.decided", parent_event_id=last_event_id,
            status=prediction.state, duration_ms=prediction.duration_ms,
            state=prediction.state, condition=prediction.condition,
            probability=prediction.probability, confidence=prediction.confidence,
            ml_status=prediction.ml_status, dl_status=prediction.dl_status,
            agent_status=prediction.agent_status,
        )
    return True
