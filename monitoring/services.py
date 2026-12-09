import json
from datetime import timedelta
from time import perf_counter
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from devices.credentials import enabled_enrollments, verifies
from devices.models import DeviceRegistration

from .events import event_record
from .models import PipelineEvent, TelemetryReading


class RateLimit(Exception):
    pass


class EnrollmentDenied(Exception):
    pass


@transaction.atomic
def ingest(device_id, secret, samples, correlation_id, started):
    device = (
        enabled_enrollments().select_for_update().filter(pk=device_id).first()
    )
    if not verifies(device, secret):
        raise EnrollmentDenied
    now = timezone.now()
    if device.intake_window_at is None or now - device.intake_window_at >= timedelta(minutes=1):
        device.intake_window_at = now
        device.intake_requests = device.intake_samples = 0
    if device.intake_requests >= 40 or device.intake_samples + len(samples) > 120:
        raise RateLimit
    device.intake_requests += 1
    device.intake_samples += len(samples)
    recent = device.connection_status == "Online"
    device.last_seen_at = now
    device.reported_online = True
    device.save(update_fields=[
        "intake_window_at", "intake_requests", "intake_samples", "last_seen_at", "reported_online",
    ])
    items = {(sample["stream_id"], sample["sequence"]): sample for sample in reversed(samples)}
    known = set(device.readings.filter(
        stream_id__in={stream for stream, _ in items}, sequence__in={sequence for _, sequence in items},
    ).values_list("stream_id", "sequence")) if items else set()
    new_samples = [sample for key, sample in items.items() if key not in known]
    TelemetryReading.objects.bulk_create(TelemetryReading(device=device, **sample) for sample in new_samples)
    if samples or not recent:
        def event(source, destination, stage, *, parent_event_id=None, **preview):
            return event_record(
                device.owner_id, source, destination, stage, device_id=device.pk,
                correlation_id=correlation_id, parent_event_id=parent_event_id, **preview,
            )

        events = []
        auth_id = None
        if not recent:
            auth_ev = event("Collector", "Django API", "collector.authenticated", online=True)
            auth_id = auth_ev.id
            events.append(auth_ev)
        if samples:
            duration = max((sample["metrics"].get("sampling_ms", 0) for sample in samples), default=0)
            latest_metrics = samples[-1].get("metrics", {})
            safe_metrics = {
                key: latest_metrics[key]
                for key in ("cpu_pct", "ram_pct", "gpu_pct", "swap_used_bytes")
                if isinstance(latest_metrics.get(key), (int, float))
            }
            payload_bytes = len(json.dumps(latest_metrics, default=str).encode("utf-8"))
            ev_collected = event(
                "Installed collector", "Local buffer", "metrics.collected",
                parent_event_id=auth_id, duration_ms=duration, received=len(samples), **safe_metrics,
            )
            ev_transmitted = event(
                "Local buffer", "Django API", "telemetry.transmitted",
                parent_event_id=ev_collected.id, received=len(samples), payload_bytes=payload_bytes,
            )
            ev_received = event(
                "Django API", "Validation", "telemetry.received",
                parent_event_id=ev_transmitted.id, schema_version=samples[0]["schema_version"],
                received=len(samples), payload_bytes=payload_bytes, **safe_metrics,
            )
            ev_stored = event(
                "Validation", "Raw telemetry", "telemetry.stored",
                parent_event_id=ev_received.id, stored=len(new_samples),
                duplicates=len(samples) - len(new_samples),
                duration_ms=(perf_counter() - started) * 1000, **safe_metrics,
            )
            events.extend((ev_collected, ev_transmitted, ev_received, ev_stored))
        PipelineEvent.objects.bulk_create(events)
    return {"accepted": len(new_samples), "duplicates": len(samples) - len(new_samples), "interval_seconds": device.interval_seconds}


def snapshot(device):
    reading = device.readings.order_by("-observed_at", "-pk").first()
    recent_processes = (
        device.readings.filter(metrics__has_key="processes", observed_at__gte=timezone.now() - timedelta(minutes=10))
        .order_by("-observed_at", "-pk").values_list("observed_at", "metrics").first()
    )
    status = device.connection_status
    stale = status != "Online" or reading is None or (
        timezone.now() - reading.observed_at > timedelta(seconds=device.timeout_seconds)
    )
    return {
        "device": str(device.pk), "label": device.label, "status": status, "stale": stale,
        "last_seen": device.last_seen_at.isoformat() if device.last_seen_at else None,
        "observed_at": reading.observed_at.isoformat() if reading else None,
        "metrics": reading.metrics if reading else {},
        "processes": recent_processes[1]["processes"] if recent_processes else None,
        "processes_at": recent_processes[0].isoformat() if recent_processes else None,
    }


def owned_devices(user):
    return DeviceRegistration.objects.filter(owner=user) if user.role == "user" else DeviceRegistration.objects.none()
