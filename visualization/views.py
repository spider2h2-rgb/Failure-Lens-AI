from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache

from accounts.models import User
from accounts.permissions import role_required
from audit.services import AUTHENTICATION_STAGES
from monitoring.services import owned_devices
from monitoring.views import pipeline_events

from .services import PIPELINE_NODES, account_activity, correlation_summaries, scoped_pipeline_events


@login_required
def activity(request):
    return redirect("dashboard:admin_pipeline" if request.user.is_platform_admin else "dashboard:user_pipeline")


def _latest_intelligence(user, selected_device):
    if user.is_platform_admin or selected_device is None:
        return None, None
    pred = selected_device.predictions.select_related("ml_model__job", "dl_model__job").first()
    prediction_data = None
    if pred is not None:
        prediction_data = {
            "id": pred.pk,
            "state": pred.state,
            "condition": pred.condition,
            "probability": pred.probability,
            "confidence": pred.confidence,
            "ml_status": pred.ml_status,
            "dl_status": pred.dl_status,
            "agent_status": pred.agent_status,
            "duration_ms": round(pred.duration_ms, 2),
            "anomaly": pred.anomaly,
            "attribution": pred.attribution,
            "recommendation": pred.recommendation,
        }
    incident = selected_device.incidents.select_related("investigation").order_by("-last_seen_at").first()
    investigation_data = None
    if incident is not None and hasattr(incident, "investigation"):
        inv = incident.investigation
        investigation_data = {
            "id": str(inv.pk),
            "incident_id": str(incident.pk),
            "condition": incident.condition,
            "severity": incident.severity,
            "status": inv.status,
            "objective": inv.objective,
            "conclusion": inv.report.get("conclusion", ""),
            "cause": inv.report.get("cause", ""),
            "activities": inv.report.get("activities", []),
        }
    return prediction_data, investigation_data


def render_activity(request):
    devices = owned_devices(request.user) if not request.user.is_platform_admin else ()
    chosen = request.GET.get("device") or None
    selected_device = None
    if devices:
        if chosen:
            try:
                selected_device = get_object_or_404(devices, pk=chosen)
            except ValidationError as exc:
                raise Http404 from exc
        else:
            selected_device = devices.first()
    device_param = str(selected_device.pk) if selected_device else None
    events_list = scoped_pipeline_events(request.user, device_id=device_param, limit=80)
    correlations = correlation_summaries(request.user, device_id=device_param)
    latest_prediction, latest_investigation = _latest_intelligence(request.user, selected_device)
    bootstrap = {
        "nodes": list(PIPELINE_NODES),
        "events": events_list,
        "correlations": correlations,
        "selected_device": device_param,
        "latest_prediction": latest_prediction,
        "latest_investigation": latest_investigation,
        "role": request.user.role,
        "is_admin": request.user.is_platform_admin,
        "auth_stages": list(AUTHENTICATION_STAGES),
    }
    return render(request, "visualization/activity.html", {
        "title": "Live Intelligence Pipeline",
        "events": account_activity(request.user.pk),
        "stages": AUTHENTICATION_STAGES,
        "monitoring_events": pipeline_events(request.user),
        "owned_devices": devices,
        "selected_device": selected_device,
        "pipeline_nodes": PIPELINE_NODES,
        "pipeline_bootstrap": bootstrap,
    })


@role_required(User.Role.ADMIN)
@never_cache
def admin_activity(request):
    return render_activity(request)


@role_required(User.Role.USER)
@never_cache
def user_activity(request):
    return render_activity(request)
