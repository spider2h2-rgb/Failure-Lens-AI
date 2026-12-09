from io import StringIO

import pandas as pd
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from preprocessing.models import PreprocessingJob

from .artifacts import parquet_bytes, read_upload
from .models import Dataset

CSV = b"observed_at,cpu_pct,ram_pct\n2026-01-01T00:00:00Z,10,40\n2026-01-01T00:00:05Z,20,\n2026-01-01T00:00:05Z,20,\n2026-01-01T00:00:10Z,30,45\n2026-01-01T00:00:15Z,32,46\n"


class RegistryTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("collector", "collector@example.test", "Example-Password-402")
        self.admin = User.objects.create_user("research", "research@example.test", "Example-Password-402", role="admin")

    def test_csv_process_preview_export_and_version(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("dashboard:dataset_import"), {
            "name": "Measured session fixture", "file": SimpleUploadedFile("telemetry.csv", CSV),
        })
        dataset = Dataset.objects.get()
        version = dataset.versions.get()
        detail = reverse("dashboard:dataset_version", args=[dataset.pk, version.version])
        self.assertRedirects(response, detail)
        self.assertEqual(version.quality["duplicate_rows"], 1)
        self.assertEqual(version.quality["missing_cells"], 2)
        self.assertEqual(bytes(version.artifact.original_bytes), CSV)
        params = {
            "timestamp": "observed_at", "timestamp_unit": "iso", "numeric": ["cpu_pct", "ram_pct"],
            "missing": "forward", "gap_seconds": 30, "align_seconds": 0,
            "window": 3, "train_fraction": 0.7, "scale": "on",
        }
        self.assertRedirects(self.client.post(reverse("dashboard:dataset_process", args=[dataset.pk, version.version]), params), detail)
        self.client.post(reverse("dashboard:dataset_process", args=[dataset.pk, version.version]), params)
        self.assertEqual(PreprocessingJob.objects.count(), 1)
        call_command("monitoring_worker", "--once", stdout=StringIO())
        job = PreprocessingJob.objects.get()
        self.assertEqual(job.status, "succeeded", job.error)
        self.assertEqual(job.report["after"]["rows"], 4)
        self.assertIn("fl_mean_cpu_pct", job.feature_descriptions)
        self.assertContains(self.client.get(detail, {"job": job.pk}), "Preprocessing results")
        trace = self.client.get(reverse("dashboard:dataset_trace", args=[dataset.pk, version.version]), {"job": job.pk, "row": 0})
        self.assertEqual(trace.status_code, 200)
        trace_payload = trace.json()
        self.assertEqual(trace_payload["raw"]["cpu_pct"], 10.0)
        self.assertIn("fl_missing_ram_pct", trace_payload["generated_features"])
        exported = self.client.get(reverse("dashboard:dataset_export", args=[dataset.pk, version.version, "csv"]), {"job": job.pk})
        self.assertIn(b"fl_mean_cpu_pct", exported.content)
        self.client.post(reverse("dashboard:dataset_add_version", args=[dataset.pk]), {
            "file": SimpleUploadedFile("telemetry.json", b'[{"cpu_pct":22,"ram_pct":50}]'),
        })
        self.assertEqual(dataset.versions.count(), 2)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(reverse("dashboard:dataset_trace", args=[dataset.pk, version.version]), {"job": job.pk, "row": 0}).status_code, 404)

    def test_parquet_import_and_public_role_permissions(self):
        content = parquet_bytes(pd.DataFrame({"count": [3, 5]}))
        _, kind, frame = read_upload(SimpleUploadedFile("counts.parquet", content))
        self.assertEqual(kind, "parquet")
        self.assertEqual(frame["count"].tolist(), [3, 5])
        self.client.force_login(self.admin)
        url = reverse("dashboard:dataset_import")
        payload = {"name": "Google trace fixture", "google_catalog": "on", "provenance": "Unit test with attributed fixture"}
        invalid_labels = self.client.post(url, {
            **payload, "label_column": "cpu_pct", "file": SimpleUploadedFile("trace.csv", CSV),
        })
        self.assertContains(invalid_labels, "without a hardware failure label")
        self.client.post(url, {**payload, "file": SimpleUploadedFile("trace.csv", CSV)})
        dataset = Dataset.objects.get()
        self.assertEqual(dataset.versions.get().source_license, "CC BY 4.0")
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("dashboard:dataset_detail", args=[dataset.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("dashboard:public_datasets")).status_code, 403)
