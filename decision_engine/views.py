from datetime import timedelta

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required
from monitoring.capture import WORKLOADS
from monitoring.events import request_event
from monitoring.services import owned_devices
from ml_engine.specs import TrainingError
from ml_engine.training import visible_models

from .deployment import calibrate_baseline, deploy
from .models import DeviceIntelligence, Prediction


class SettingsForm(forms.Form):
    interval_seconds = forms.IntegerField(min_value=15, max_value=300, label="ML inference interval (seconds)")
    dl_check_seconds = forms.IntegerField(min_value=30, max_value=3600, label="Independent LSTM check interval (seconds)")
    critical_ram_floor_pct = forms.FloatField(min_value=.1, max_value=5, required=False,
        label="Reviewed critical available RAM floor (%)", help_text="Leave empty to keep the independent safety rule disabled.")


@role_required(User.Role.USER)
@never_cache
def predictions(request):
    devices = owned_devices(request.user)
    page = Paginator(Prediction.objects.filter(device__in=devices).select_related("device", "ml_model__job", "dl_model__job"), 18).get_page(request.GET.get("page"))
    from .quality import monitored_quality

    return render(request, "intelligence/predictions.html", {
        "title": "Failure Predictions", "page_obj": page, "quality": monitored_quality(devices),
        "profiles": DeviceIntelligence.objects.filter(device__in=devices).select_related("device", "ml_model__job", "dl_model__job"),
        "devices": devices,
    })


@role_required(User.Role.USER)
@never_cache
def device_settings(request, pk):
    device = get_object_or_404(owned_devices(request.user), pk=pk)
    profile = getattr(device, "intelligence", None)
    initial = {key: getattr(profile, key) for key in SettingsForm.base_fields} if profile else {"interval_seconds": 30, "dl_check_seconds": 300}
    return render(request, "intelligence/device.html", {
        "title": f"{device.label} intelligence", "device": device, "profile": profile, "form": SettingsForm(initial=initial),
        "sessions": device.captures.filter(state="stopped", dataset__isnull=False).select_related("dataset"),
        "workloads": WORKLOADS, "baselines": device.baselines.all(),
    })


@role_required(User.Role.USER)
@require_POST
def configure(request, pk):
    device = get_object_or_404(owned_devices(request.user), pk=pk)
    form = SettingsForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose valid inference intervals and a reviewed memory floor.")
    else:
        with transaction.atomic():
            profile, _ = DeviceIntelligence.objects.select_for_update().get_or_create(device=device)
            for key, value in form.cleaned_data.items():
                setattr(profile, key, value)
            profile.due_at = timezone.now()
            profile.lease = None
            profile.save()
            request_event(request, "inference.configured", device_id=device.pk)
        messages.success(request, "Device intelligence settings updated.")
    return redirect("dashboard:intelligence_device", pk=pk)


@role_required(User.Role.USER)
@require_POST
def deployment(request, pk, layer):
    device = get_object_or_404(owned_devices(request.user), pk=pk)
    operation = request.POST.get("operation")
    model = None
    try:
        if operation == "deploy":
            from uuid import UUID

            model = get_object_or_404(visible_models(request.user), pk=UUID(request.POST.get("model", "")))
        elif operation not in {"rollback", "disable"}:
            raise TrainingError("Choose a deployment operation.")
        deploy(request.user, device, layer, model, rollback=operation == "rollback")
    except (TrainingError, ValueError) as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Deployment slot updated.")
    return redirect("dashboard:intelligence_device", pk=pk)


@role_required(User.Role.USER)
@require_POST
def baseline(request, pk):
    device = get_object_or_404(owned_devices(request.user), pk=pk)
    identifier = request.POST.get("session", "")
    context = request.POST.get("context", "")
    if not identifier.isdigit() or len(identifier) > 18 or not request.POST.get("verified") or context not in dict(WORKLOADS):
        messages.error(request, "Select a recording and confirm that you reviewed it as normal.")
    else:
        session = get_object_or_404(device.captures.filter(dataset__isnull=False), pk=int(identifier))
        version = session.dataset.versions.first()
        try:
            if version is None:
                raise TrainingError("The selected recording has no saved version.")
            calibrate_baseline(request.user, device, session, version, context)
        except TrainingError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Reviewed normal baseline saved.")
    return redirect("dashboard:intelligence_device", pk=pk)


class OutcomeForm(forms.Form):
    occurred = forms.TypedChoiceField(choices=(("yes", "Occurred"), ("no", "Did not occur")), coerce=lambda value: value == "yes")
    occurred_at = forms.DateTimeField(required=False)
    reference = forms.CharField(max_length=180)


@role_required(User.Role.USER)
@require_POST
def review_outcome(request, pk):
    with transaction.atomic():
        prediction = get_object_or_404(Prediction.objects.select_for_update(), pk=pk, device__owner=request.user)
        form = OutcomeForm(request.POST)
        end = prediction.observed_at + timedelta(seconds=prediction.horizon_seconds or 0)
        if prediction.predicted_positive is None or not prediction.horizon_seconds or not form.is_valid():
            messages.error(request, "Choose a predictive window and provide an independently verified outcome reference.")
        elif form.cleaned_data["occurred"] and not (
            form.cleaned_data["occurred_at"] and prediction.observed_at < form.cleaned_data["occurred_at"] <= min(end, timezone.now())
        ):
            messages.error(request, "Enter the observed event time within the prediction horizon.")
        elif not form.cleaned_data["occurred"] and timezone.now() < end:
            messages.error(request, "Wait for the full observation horizon before judging a negative outcome.")
        else:
            prediction.verified_outcome = form.cleaned_data["occurred"]
            prediction.verified_event_at = form.cleaned_data["occurred_at"] if prediction.verified_outcome else None
            prediction.outcome_reference = form.cleaned_data["reference"]
            prediction.outcome_reviewed_at = timezone.now()
            prediction.save(update_fields=["verified_outcome", "verified_event_at", "outcome_reference", "outcome_reviewed_at"])
            request_event(request, "prediction.outcome_reviewed", device_id=prediction.device_id)
            messages.success(request, "Independent outcome review saved.")
    return redirect("dashboard:intelligence_predictions")
