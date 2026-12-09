import pandas as pd

from django import forms
from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from accounts.models import User
from accounts.permissions import role_required
from datasets.artifacts import DatasetError, read_parquet
from datasets.models import Dataset
from datasets.services import store_version
from monitoring.models import CollectionSession


class RecordingChoice(forms.ModelMultipleChoiceField):
    def label_from_instance(self, session):
        return f"{session.name} · {session.device.label} · {session.created_at:%Y-%m-%d %H:%M}"


class CohortForm(forms.Form):
    name = forms.CharField(max_length=120)
    sessions = RecordingChoice(queryset=CollectionSession.objects.none(), help_text="Choose 3–12 independently recorded sessions from one device.")
    normal_reviewed = forms.BooleanField(required=False, label="I independently reviewed these sessions as normal for LSTM training")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sessions"].queryset = CollectionSession.objects.filter(
            device__owner=user, state="stopped", dataset__isnull=False,
        ).select_related("device", "dataset")

    def clean_sessions(self):
        sessions = list(self.cleaned_data["sessions"])
        if not 3 <= len(sessions) <= 12 or len({item.device_id for item in sessions}) != 1:
            raise forms.ValidationError("Choose 3–12 completed recordings from one device.")
        return sessions


def cohort_frame(sessions, normal_reviewed):
    tables = []
    device = sessions[0].device
    for session in sessions:
        source = session.dataset.versions.filter(provenance__collection_session=session.pk).first()
        if source is None:
            raise DatasetError("Some selected sessions have no original saved capture version.")
        if normal_reviewed and device.incidents.filter(
            confirmed_abnormal=True, opened_at__lte=session.stopped_at, last_seen_at__gte=session.created_at,
        ).exists():
            raise DatasetError("A confirmed abnormal incident overlaps a proposed normal recording.")
        frame = read_parquet(source.artifact.parquet_bytes)
        frame["session_id"] = f"capture-{session.pk}"
        if normal_reviewed:
            frame["normal_review"] = "reviewed_normal"
        tables.append(frame)
    return pd.concat(tables, ignore_index=True)


@role_required(User.Role.USER)
@never_cache
@require_http_methods(["GET", "POST"])
def build(request):
    form = CohortForm(request.POST if request.method == "POST" else None, user=request.user)
    if request.method == "POST" and form.is_valid():
        selected = form.cleaned_data["sessions"]
        reviewed = form.cleaned_data["normal_reviewed"]
        try:
            frame = cohort_frame(selected, reviewed)
            with transaction.atomic():
                dataset = Dataset.objects.create(
                    owner=request.user, device=selected[0].device, scope="personal", name=form.cleaned_data["name"],
                )
                lineage = {"capture_ids": [item.pk for item in selected], "schema_version": 1,
                           "normal_reviewed_at": timezone.now().isoformat() if reviewed else None}
                version = store_version(request, dataset, frame, label="workload_context", provenance=lineage)
                if reviewed:
                    version = store_version(request, dataset, frame, label="normal_review", provenance=lineage)
        except DatasetError as exc:
            form.add_error("sessions", str(exc))
        else:
            messages.success(request, "Owned recordings combined with independent session IDs.")
            return redirect("dashboard:dataset_version", pk=dataset.pk, version=version.version)
    return render(request, "intelligence/cohort.html", {"title": "Prepare training recordings", "form": form})
