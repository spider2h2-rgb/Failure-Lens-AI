from django import forms

from .catalog import GOOGLE_TRACE


class ImportForm(forms.Form):
    name = forms.CharField(max_length=120, required=False)
    file = forms.FileField(help_text="CSV, Parquet or JSON. Up to 8 MiB and 50,000 rows.")
    google_catalog = forms.BooleanField(label="Use Google Borg trace attribution", required=False)
    source_url = forms.URLField(required=False, max_length=200, assume_scheme="https")
    source_license = forms.CharField(required=False, max_length=160, label="Source license or usage permission")
    provenance = forms.CharField(required=False, max_length=500, widget=forms.Textarea(attrs={"rows": 3}),
                                 help_text="Describe the release, selected files, schema or subset, and timestamp or unit conventions.")
    label_column = forms.CharField(required=False, max_length=100,
                                   help_text="Use only a column with independently recorded outcomes.")

    def __init__(self, *args, public=False, adding=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.public = public
        if adding:
            self.fields["name"].required = True
        else:
            del self.fields["name"]
        if not public:
            del self.fields["google_catalog"]

    def clean(self):
        data = super().clean()
        if self.public and data.get("google_catalog"):
            data["source_url"], data["source_license"] = GOOGLE_TRACE[1:]
        if self.public:
            for field in ("source_url", "source_license", "provenance"):
                if not data.get(field):
                    self.add_error(field, "Public datasets require verified provenance.")
        source = data.get("source_url", "").lower().strip("/")
        workload_sources = (
            GOOGLE_TRACE[1].lower(), "https://storage.googleapis.com/clusterdata-",
            "https://github.com/alibaba/clusterdata",
        )
        if data.get("label_column") and any(source.startswith(prefix) for prefix in workload_sources):
            self.add_error("label_column", "Use these workload traces without a hardware failure label.")
        return data
