from django import forms

from datasets.models import DatasetVersion
from datasets.services import allowed_datasets

from .models import TrainingJob
from .specs import DEFAULTS, TASKS, config_for


class SourceField(forms.ModelChoiceField):
    def label_from_instance(self, version):
        label = version.label_column or "independent label missing"
        return f"{version.dataset.name} · v{version.version} · {label}"


class TrainingForm(forms.Form):
    dataset_version = SourceField(queryset=DatasetVersion.objects.none())
    algorithm = forms.ChoiceField(choices=TrainingJob.Algorithm.choices, initial="xgboost")
    task = forms.ChoiceField(choices=TASKS, initial="normal_workload")
    positive = forms.CharField(max_length=50, label="Positive outcome or reviewed normal value", initial="1")
    timestamp = forms.CharField(max_length=100, initial="observed_at", label="Timestamp column")
    timestamp_unit = forms.ChoiceField(choices=[("iso", "ISO timestamp"), ("s", "Seconds"), ("ms", "Milliseconds"), ("us", "Microseconds")])
    session = forms.CharField(max_length=100, initial="session_id", label="Independent session column")
    entity = forms.CharField(max_length=100, initial="device_id", label="Device or machine column")
    metrics = forms.CharField(max_length=550, help_text="Comma-separated numeric columns in the order used for inference.")
    cadence_seconds = forms.IntegerField(min_value=1, max_value=3600, initial=5, label="Sample period in seconds")
    window = forms.IntegerField(min_value=3, max_value=48, initial=6, label="Samples per window")
    gap_seconds = forms.IntegerField(min_value=1, max_value=7200, initial=30, label="Maximum gap in seconds")
    horizon_seconds = forms.IntegerField(min_value=0, max_value=86400, initial=60, label="Prediction horizon in seconds")
    trees = forms.IntegerField(min_value=10, max_value=240, initial=80, label="Tree count")
    depth = forms.IntegerField(min_value=1, max_value=9, initial=4)
    epochs = forms.IntegerField(min_value=1, max_value=24, initial=6)
    hidden = forms.IntegerField(min_value=4, max_value=48, initial=24, label="LSTM hidden size")
    verified = forms.BooleanField(label="I verified the source, independent outcome labels and session grouping")

    def __init__(self, *args, user, deep=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["dataset_version"].queryset = DatasetVersion.objects.select_related("dataset").filter(dataset__in=allowed_datasets(user))
        choices = TrainingJob.Algorithm.choices
        self.fields["algorithm"].choices = [choice for choice in choices if (choice[0] == "lstm") == deep]
        self.fields["task"].choices = [choice for choice in TASKS if (choice[0] == "normal_anomaly") == deep]
        if deep:
            self.fields["algorithm"].initial = "lstm"
            self.fields["task"].initial = "normal_anomaly"
            self.fields["horizon_seconds"].widget = forms.HiddenInput()
            del self.fields["trees"], self.fields["depth"]
        else:
            del self.fields["epochs"], self.fields["hidden"]

    def clean(self):
        cleaned = super().clean()
        names = [name.strip() for name in cleaned.get("metrics", "").split(",") if name.strip()]
        if not 1 <= len(names) <= 12 or len(set(names)) != len(names):
            self.add_error("metrics", "Select 1 to 12 distinct measurement columns.")
        version = cleaned.get("dataset_version")
        if version:
            if not version.label_column:
                self.add_error("dataset_version", "This version has no independently recorded label column.")
            if set(names + [cleaned.get(key) for key in ("timestamp", "session", "entity")]) - set(version.schema):
                self.add_error("metrics", "The selected source is missing one or more configured columns.")
        if cleaned.get("gap_seconds", 0) < cleaned.get("cadence_seconds", 0):
            self.add_error("gap_seconds", "Use a gap at least as large as the sampling period.")
        cleaned["metrics"] = names
        return cleaned

    def config(self):
        values = {key: self.cleaned_data[key] for key in DEFAULTS if key in self.cleaned_data}
        values["label"] = self.cleaned_data["dataset_version"].label_column
        if self.cleaned_data["task"] in {"normal_workload", "normal_anomaly"}:
            values["horizon_seconds"] = 0
        return config_for(values)
