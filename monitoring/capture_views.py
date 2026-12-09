from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import User
from accounts.permissions import role_required
from collector.schema import UNITS
from datasets.artifacts import DatasetError, csv_export
from datasets.models import Dataset
from datasets.services import store_version

from .capture import WORKLOADS, capture_frame
from .events import request_event
from .models import CaptureSpan, CollectionSession
from .services import owned_devices


class LabelForm(forms.Form):
    workload = forms.ChoiceField(choices=WORKLOADS)
    notes = forms.CharField(required=False, max_length=500, label="Observed performance issues",
                            widget=forms.Textarea(attrs={"rows": 2}))


class CaptureForm(LabelForm):
    device = forms.ModelChoiceField(queryset=None)
    name = forms.CharField(max_length=100, label="Session name")
    field_order = ("device", "name", "workload", "notes")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["device"].queryset = owned_devices(user)


def _owned(request):
    return CollectionSession.objects.filter(device__owner=request.user).select_related("device")


@role_required(User.Role.USER)
@never_cache
@require_http_methods(["GET", "POST"])
def index(request):
    form = CaptureForm(request.POST if request.method == "POST" else None, user=request.user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            device = get_object_or_404(owned_devices(request.user).select_for_update(), pk=form.cleaned_data["device"].pk)
            if device.captures.exclude(state="stopped").exists():
                form.add_error("device", "Stop the current recording session for this device first.")
            else:
                session = CollectionSession.objects.create(device=device, name=form.cleaned_data["name"])
                CaptureSpan.objects.create(session=session, started_at=timezone.now(),
                    workload=form.cleaned_data["workload"], notes=form.cleaned_data["notes"])
                request_event(request, "collection.started", device_id=device.pk, action="start")
                return redirect("dashboard:capture", pk=session.pk)
    return render(request, "monitoring/captures.html", {
        "title": "Data Collection", "form": form,
        "page_obj": Paginator(_owned(request), 15).get_page(request.GET.get("page")),
    })


@role_required(User.Role.USER)
@never_cache
def detail(request, pk):
    session = get_object_or_404(_owned(request), pk=pk)
    return render(request, "monitoring/capture.html", {
        "title": session.name, "session": session, "spans": session.spans.all(), "form": LabelForm(),
    })


@role_required(User.Role.USER)
@require_POST
def control(request, pk, action):
    try:
        with transaction.atomic():
            session = get_object_or_404(_owned(request).select_for_update(), pk=pk)
            now = timezone.now()
            form = LabelForm(request.POST)
            if action in {"pause", "stop", "label"} and session.state == "running":
                session.spans.filter(ended_at__isnull=True).update(ended_at=now)
                if action == "label":
                    if not form.is_valid():
                        raise DatasetError("Choose a valid workload and note.")
                    CaptureSpan.objects.create(session=session, started_at=now, **form.cleaned_data)
                else:
                    session.state = "paused" if action == "pause" else "stopped"
            elif action == "resume" and session.state == "paused":
                if not form.is_valid():
                    raise DatasetError("Choose a valid workload and note.")
                CaptureSpan.objects.create(session=session, started_at=now, **form.cleaned_data)
                session.state = "running"
            elif action == "stop" and session.state == "paused":
                session.state = "stopped"
            elif action == "save" and session.state == "stopped":
                frame = capture_frame(session)
                dataset = session.dataset
                if dataset is None:
                    dataset = Dataset.objects.create(owner=request.user, device=session.device, name=session.name, scope="personal")
                latest = dataset.versions.first()
                if latest is None or latest.record_count < len(frame):
                    store_version(request, dataset, frame, provenance={
                        "collection_session": session.pk,
                        "device_id": str(session.device_id),
                        "schema_version": 1,
                        "units": {name: value for name, value in UNITS.items() if name in frame.columns},
                    })
                session.dataset = dataset
            elif action == "delete" and session.state == "stopped":
                request_event(request, "collection.deleted", device_id=session.device_id)
                session.delete()
                return redirect("dashboard:collection")
            elif action not in {"pause", "resume", "stop", "save", "delete", "label"}:
                raise Http404
            else:
                raise DatasetError("This action is unavailable in the current session state.")
            if session.state == "stopped" and session.stopped_at is None:
                session.stopped_at = now
            session.save(update_fields=["state", "stopped_at", "dataset"])
            request_event(request, "collection.interaction", device_id=session.device_id, action=action)
    except DatasetError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Collection session updated.")
    return redirect("dashboard:capture", pk=pk)


@role_required(User.Role.USER)
@never_cache
def export(request, pk):
    session = get_object_or_404(_owned(request), pk=pk)
    try:
        frame = capture_frame(session)
    except DatasetError as exc:
        messages.error(request, str(exc))
        return redirect("dashboard:capture", pk=pk)
    response = HttpResponse(csv_export(frame), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="failurelens-collection.csv"'
    return response

