import math

from django import forms

from collector.schema import METRICS


class ProcessingForm(forms.Form):
    timestamp = forms.ChoiceField(label="Timestamp column", required=False)
    timestamp_unit = forms.ChoiceField(choices=(("iso", "ISO date and time"), ("s", "Seconds"), ("ms", "Milliseconds"), ("us", "Microseconds")))
    entity = forms.ChoiceField(label="Machine, device or task identifier", required=False)
    numeric = forms.MultipleChoiceField(required=False, label="Numeric columns",
                                        help_text="Leave empty for automatic selection of up to 24 numeric columns.")
    missing = forms.ChoiceField(choices=(("preserve", "Preserve missing values"), ("forward", "Forward-fill recent device gauges")))
    gap_seconds = forms.IntegerField(min_value=1, max_value=86400, initial=30, label="Maximum gap in seconds")
    align_seconds = forms.IntegerField(min_value=0, max_value=86400, initial=0, label="Alignment interval in seconds",
                                     help_text="Zero preserves observation timestamps.")
    window = forms.IntegerField(min_value=3, max_value=60, initial=5, label="Trailing window size")
    train_fraction = forms.FloatField(min_value=0.5, max_value=0.95, initial=0.7, label="Training fraction")
    scale = forms.BooleanField(required=False, initial=True, label="Add training-fitted standard scores")
    conversions = forms.JSONField(required=False, widget=forms.Textarea(attrs={"rows": 3}),
                                  help_text='Optional mapping: {"memory_mib":{"metric":"ram_used_bytes","multiplier":1048576}}')

    def __init__(self, *args, version, **kwargs):
        self.version = version
        super().__init__(*args, **kwargs)
        columns = [(name, name) for name in version.schema if name != version.label_column]
        for field in ("timestamp", "entity"):
            self.fields[field].choices = [("", "None"), *columns]
        self.fields["numeric"].choices = columns
        if "observed_at" in version.schema:
            self.fields["timestamp"].initial = "observed_at"
        if "device_id" in version.schema:
            self.fields["entity"].initial = "device_id"

    def clean(self):
        data = super().clean()
        time, entity = data.get("timestamp"), data.get("entity")
        numeric = data.get("numeric", [])
        if time and time == entity:
            self.add_error("entity", "Choose a field distinct from the timestamp.")
        if any(column in {time, entity} for column in numeric) or len(numeric) > 24:
            self.add_error("numeric", "Choose up to 24 measurement columns, excluding time and identifiers.")
        conversions = data.get("conversions") or {}
        if not isinstance(conversions, dict) or len(set(numeric) | set(conversions)) > 24:
            self.add_error("conversions", "Use a mapping with at most 24 total selected numeric columns.")
            return data
        targets = []
        for field, conversion in conversions.items():
            if (
                field not in self.version.schema or field in {time, entity, self.version.label_column}
                or not isinstance(conversion, dict) or set(conversion) != {"metric", "multiplier"}
                or not isinstance(conversion["metric"], str) or conversion["metric"] not in METRICS
                or type(conversion["multiplier"]) not in (int, float)
                or not 0 < conversion["multiplier"] <= 1e15 or not math.isfinite(conversion["multiplier"])
            ):
                self.add_error("conversions", "Use a source measurement and a known canonical metric with a positive multiplier.")
                break
            targets.append(conversion["metric"])
        if len(set(targets)) != len(targets) or set(targets) & (set(numeric) - set(conversions)):
            self.add_error("conversions", "Each canonical metric must have one source.")
        data["conversions"] = conversions
        data["label"] = self.version.label_column
        return data
