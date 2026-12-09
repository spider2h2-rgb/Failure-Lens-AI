from datetime import timedelta
from time import perf_counter
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from devices.credentials import enabled_enrollments
from monitoring.events import emit
from notifications.services import notify

from .models import ActionProposal, CollectorGrant


class ActionError(ValueError):
    pass


REMOTE = {"restart_service", "stop_test_process"}
LABELS = {
    "interval": ("Reduce monitoring overhead or adjust recording fidelity.", "Sampling changes on the next collector refresh.", "Longer intervals can miss short-lived changes."),
    "notice": ("Record a notification within this workspace.", "The device owner receives an in-app follow-up.", "The workspace gains another notification."),
    "verify": ("Compare new readings against the current evidence.", "Follow-up measurements become available for review.", "A short observation can remain inconclusive."),
    "restart_service": ("Recover an explicitly authorized test service.", "The service may resume its intended work after restarting.", "Service availability can be interrupted and in-flight test work may be lost."),
    "stop_test_process": ("End an explicitly authorized test workload.", "The process stops consuming resources.", "The test may lose in-progress work."),
}


def _measurement(device):
    reading = device.readings.order_by("-observed_at", "-pk").first()
    if reading is None:
        return {}
    return {
        "sample_at": reading.observed_at.isoformat(),
        **{name: reading.metrics[name] for name in ("ram_available_bytes", "ram_pct", "cpu_pct") if name in reading.metrics},
    }


def propose(device, kind, parameters, *, investigation=None):
    if kind not in LABELS:
        raise ActionError("This action is unavailable.")
    reason, benefit, risk = LABELS[kind]
    if kind == "interval" and (type(parameters.get("seconds")) is not int or not 2 <= parameters["seconds"] <= 300):
        raise ActionError("Enter a sampling interval from 2 to 300 seconds.")
    if kind in REMOTE:
        try:
            grant_id = UUID(str(parameters.get("grant")))
        except ValueError as exc:
            raise ActionError("Select a current collector authorization.") from exc
        grant = CollectorGrant.objects.filter(
            device=device, grant_id=grant_id, kind=kind,
            last_seen_at__gte=timezone.now() - timedelta(seconds=40),
        ).first()
        if grant is None:
            raise ActionError("The collector authorization is missing or stale.")
        parameters = {"grant": str(grant.grant_id), "fingerprint": grant.fingerprint, "target": grant.label}
    elif kind == "interval":
        parameters = {"seconds": parameters["seconds"]}
    else:
        parameters = {}
    if device.action_proposals.filter(status__in=("proposed", "approved", "dispatched")).count() >= 12:
        raise ActionError("Review pending proposals before adding more.")
    proposal = ActionProposal.objects.create(
        device=device, kind=kind, parameters=parameters, investigation=investigation,
        reason=reason, benefit=benefit, risk=risk, evidence=_measurement(device),
        expires_at=timezone.now() + timedelta(minutes=15),
    )
    emit(device.owner_id, "Investigation workspace", "Approval queue", "action.proposed",
         device_id=device.pk, correlation_id=proposal.pk, action=kind)
    return proposal


def propose_recovery_review(investigation):
    try:
        return propose(investigation.incident.device, "verify", {}, investigation=investigation)
    except ActionError:
        return None


def _log(proposal, stage, status="success", duration_ms=0):
    emit(proposal.device.owner_id, "Approval workspace", "Action audit", stage,
         device_id=proposal.device_id, correlation_id=proposal.pk, status=status,
         duration_ms=duration_ms, action=proposal.kind)


def _verify_later(proposal):
    if proposal.evidence:
        proposal.verification_due_at = timezone.now() + timedelta(seconds=30)
    else:
        proposal.verification = {"status": "Inconclusive", "detail": "No pre-action telemetry was available."}


@transaction.atomic
def decide_action(user, proposal_id, approved):
    proposal = ActionProposal.objects.select_for_update().select_related("device").filter(
        pk=proposal_id, device__owner=user, device__owner__role="user", device__owner__is_active=True,
    ).first()
    if proposal is None or proposal.status != "proposed":
        raise ActionError("This action is outside your workspace or has already been reviewed.")
    if proposal.expires_at and proposal.expires_at <= timezone.now():
        raise ActionError("This proposal expired. Create a fresh proposal from current evidence.")
    proposal.approved_by, proposal.decided_at = user, timezone.now()
    proposal.status = "approved" if approved else "rejected"
    if not approved:
        proposal.save()
        _log(proposal, "action.rejected")
        return
    _log(proposal, "action.approved")
    if proposal.kind in REMOTE:
        proposal.save()
        return
    started = perf_counter()
    if proposal.kind == "interval":
        proposal.device.interval_seconds = proposal.parameters["seconds"]
        proposal.device.save(update_fields=["interval_seconds"])
        proposal.result = {"detail": "Saved the approved sampling interval.", "interval_seconds": proposal.device.interval_seconds}
    elif proposal.kind == "notice":
        notify(user, "Monitoring follow-up", f"An approved follow-up was recorded for {proposal.device.label}.")
        proposal.result = {"detail": "Workspace notification created."}
    elif proposal.kind == "verify":
        proposal.result = {"detail": "Recovery observation scheduled."}
    else:
        raise ActionError("This action is unavailable.")
    proposal.status, proposal.executed_at = "executed", timezone.now()
    _verify_later(proposal)
    proposal.save()
    _log(proposal, "action.executed", duration_ms=(perf_counter() - started) * 1000)


def allowed_approver(proposal):
    return bool(
        proposal.approved_by_id == proposal.device.owner_id
        and enabled_enrollments().filter(pk=proposal.device_id).exists()
    )


def store_receipt(proposal, code):
    if proposal.status != "dispatched" or not allowed_approver(proposal):
        return
    proposal.status = "executed" if code == "executed" else "failed"
    proposal.executed_at = timezone.now()
    proposal.result = {"collector_status": code}
    if code == "executed":
        _verify_later(proposal)
    proposal.save()
    _log(proposal, "action.executed", status=proposal.status)


def verify_one():
    now = timezone.now()
    with transaction.atomic():
        proposal = ActionProposal.objects.select_for_update().select_related("device").filter(
            status="executed", verification_due_at__lte=now,
        ).order_by("verification_due_at").first()
        if proposal is None:
            ActionProposal.objects.filter(status__in=("approved", "dispatched", "proposed"), expires_at__lte=now).update(status="expired")
            return False
        samples = list(proposal.device.readings.filter(
            observed_at__gt=proposal.executed_at,
        ).order_by("-observed_at", "-pk")[:6])
        if len(samples) < 3 and now - proposal.executed_at < timedelta(minutes=15):
            proposal.verification_due_at = now + timedelta(seconds=30)
            proposal.save(update_fields=["verification_due_at"])
            return True
        if len(samples) < 3 or proposal.device.connection_status != "Online":
            outcome = {"status": "Inconclusive", "detail": "Three fresh online measurements were unavailable."}
        else:
            after = {key: samples[0].metrics[key] for key in ("ram_available_bytes", "ram_pct", "cpu_pct") if key in samples[0].metrics}
            measured = {key: after[key] - proposal.evidence[key] for key in after if key in proposal.evidence}
            outcome = {"status": "Observed" if measured else "Inconclusive", "sample_count": len(samples),
                       "before": proposal.evidence, "after": after, "difference": measured}
        proposal.verification = outcome
        proposal.verification_due_at = None
        proposal.save(update_fields=["verification", "verification_due_at"])
        _log(proposal, "recovery.verified", status=outcome["status"].lower())
        return True
