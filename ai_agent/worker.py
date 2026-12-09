import uuid
from datetime import timedelta
from time import perf_counter

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from devices.credentials import enabled_enrollments
from monitoring.events import emit

from .investigation import investigation_report
from .models import Investigation


@transaction.atomic
def claim():
    now = timezone.now()
    record = Investigation.objects.select_for_update().filter(
        Q(status="queued") | Q(status="running", started_at__lt=now - timedelta(minutes=10))
    ).order_by("created_at").first()
    if record is None:
        return None
    record.status, record.started_at, record.lease = "running", now, uuid.uuid4()
    record.save(update_fields=["status", "started_at", "lease"])
    return record


def investigate_one():
    record = claim()
    if record is None:
        return False
    incident, started = record.incident, perf_counter()
    device = incident.device
    preferences = getattr(device.owner, "agent_preferences", None)
    status = "completed"
    objective, report = "", {}
    if not enabled_enrollments().filter(pk=device.pk).exists() or (preferences and not preferences.enabled):
        status = "cancelled"
        report = {"conclusion": "Authorization or investigation preference changed."}
    else:
        emit(device.owner_id, "Investigation queue", "Investigation agent", "agent.activated",
             device_id=device.pk, correlation_id=record.pk)
        try:
            objective, report = investigation_report(record, allow_provider=bool(preferences and preferences.provider_summary))
        except (RuntimeError, TypeError, ValueError, ImportError, OSError, KeyError):
            status = "failed"
            report = {"conclusion": "The investigation could not complete safely from the available evidence."}
    with transaction.atomic():
        claimed = Investigation.objects.select_for_update().filter(pk=record.pk, lease=record.lease, status="running").first()
        if not claimed:
            return True
        claimed.objective, claimed.report, claimed.status = objective, report, status
        claimed.finished_at = timezone.now()
        claimed.save(update_fields=["objective", "report", "status", "finished_at"])
        if incident.prediction:
            incident.prediction.agent_status = status.capitalize()
            incident.prediction.save(update_fields=["agent_status"])
        if status == "completed":
            from actions.services import propose_recovery_review

            propose_recovery_review(claimed)
        emit(device.owner_id, "Investigation agent", "Incident evidence", "agent.finished", status=status,
             device_id=device.pk, correlation_id=record.pk, duration_ms=(perf_counter() - started) * 1000)
    return True
