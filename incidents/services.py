from datetime import timedelta

from django.utils import timezone

from ai_agent.models import Investigation
from monitoring.events import emit
from notifications.services import notify

from .models import Incident

ESCALATIONS = {"High Risk", "Critical", "Investigation Required"}


def escalate(profile, prediction):
    if prediction.state not in ESCALATIONS:
        return
    device = profile.device
    owner = device.owner
    now = timezone.now()
    incident, created = Incident.objects.get_or_create(
        device=device, condition=prediction.condition, state="open",
        defaults={"severity": prediction.state, "prediction": prediction},
    )
    if not created:
        incident.occurrences += 1
        incident.severity = "Critical" if "Critical" in {prediction.state, incident.severity} else prediction.state
        incident.prediction = prediction
        incident.save(update_fields=["occurrences", "severity", "prediction", "last_seen_at"])
    preferences = getattr(owner, "agent_preferences", None)
    cooldown = preferences.cooldown_seconds if preferences else 900
    cooled = not profile.last_alert_at or now - profile.last_alert_at >= timedelta(seconds=cooldown)
    first_critical = prediction.state == "Critical" and profile.last_alert_state != "Critical"
    if created or cooled or first_critical:
        notify(owner, prediction.state, f"{device.label}: {prediction.condition}. Review the incident evidence.")
        profile.last_alert_at, profile.last_alert_state = now, prediction.state
    if preferences is not None and not preferences.enabled:
        prediction.agent_status = "Disabled"
    elif not hasattr(incident, "investigation") and (cooled or first_critical or created):
        if Investigation.objects.filter(status__in=("queued", "running")).count() >= 32:
            prediction.agent_status = "Queue full"
        else:
            investigation = Investigation.objects.create(incident=incident)
            prediction.agent_status = "Queued"
            emit(owner.pk, "Decision engine", "Investigation queue", "agent.queued",
                 device_id=device.pk, correlation_id=investigation.pk)
    else:
        prediction.agent_status = "Existing investigation" if hasattr(incident, "investigation") else "Cooldown"
    prediction.save(update_fields=["agent_status"])
