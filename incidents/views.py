from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required
from monitoring.events import request_event

from .models import Incident


class ReviewForm(forms.Form):
    confirmed = forms.BooleanField(required=False, label="Confirm independently observed abnormal behavior")
    cause = forms.ChoiceField(required=False, choices=(
        ("", "Unverified"), ("memory_pressure", "Memory pressure"), ("cpu", "CPU"),
        ("disk", "Disk"), ("network", "Network"), ("other", "Other"),
    ))
    source = forms.CharField(required=False, max_length=180, label="Independent evidence reference")
    close = forms.BooleanField(required=False, label="Close this incident")


def _owned(request):
    return Incident.objects.filter(device__owner=request.user).select_related("device", "prediction")


@role_required(User.Role.USER)
@never_cache
def index(request):
    page = Paginator(_owned(request), 18).get_page(request.GET.get("page"))
    verified = _owned(request).exclude(verified_cause="").filter(investigation__status="completed").select_related("investigation")
    resolved = [(item.verified_cause, item.investigation.report.get("cause")) for item in verified[:200]]
    comparable = [(a, b) for a, b in resolved if b and b != "unknown"]
    return render(request, "intelligence/incidents.html", {
        "title": "Incident History", "page_obj": page, "verified": len(resolved),
        "comparable": len(comparable), "correct": sum(a == b for a, b in comparable),
    })


@role_required(User.Role.ADMIN)
@never_cache
def aggregate(request):
    groups = Incident.objects.values("severity", "state").annotate(total=Count("id")).order_by("severity", "state")
    return render(request, "intelligence/aggregate.html", {"title": "Incident Management", "groups": groups})


@role_required(User.Role.USER)
@never_cache
def detail(request, pk):
    incident = get_object_or_404(_owned(request), pk=pk)
    return render(request, "intelligence/incident.html", {
        "title": incident.condition, "incident": incident, "investigation": getattr(incident, "investigation", None),
        "form": ReviewForm(initial={"confirmed": incident.confirmed_abnormal, "cause": incident.verified_cause,
                                    "source": incident.cause_source}),
    })


@role_required(User.Role.USER)
@require_POST
def review(request, pk):
    form = ReviewForm(request.POST)
    with transaction.atomic():
        incident = get_object_or_404(_owned(request).select_for_update(), pk=pk)
        if not form.is_valid() or (form.cleaned_data["cause"] and not form.cleaned_data["source"]):
            messages.error(request, "Provide an independent evidence reference when verifying a cause.")
        else:
            data = form.cleaned_data
            incident.confirmed_abnormal = data["confirmed"]
            incident.verified_cause, incident.cause_source = data["cause"], data["source"]
            if data["close"]:
                incident.state, incident.closed_at = "closed", timezone.now()
            incident.save(update_fields=["confirmed_abnormal", "verified_cause", "cause_source", "state", "closed_at"])
            if incident.confirmed_abnormal:
                affected = incident.device.captures.filter(
                    created_at__lte=incident.last_seen_at, stopped_at__gte=incident.opened_at,
                ).values_list("dataset_id", flat=True)
                incident.device.baselines.filter(dataset_version__dataset_id__in=affected).delete()
            request_event(request, "incident.reviewed", device_id=incident.device_id)
            messages.success(request, "Incident review saved.")
    return redirect("dashboard:intelligence_incident", pk=pk)
