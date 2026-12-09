import gzip
import io
from hashlib import sha256
from pathlib import Path

import pandas as pd
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from datasets.artifacts import MAX_ROWS, MAX_UPLOAD, DatasetError
from datasets.catalog import GOOGLE_TRACE
from datasets.models import Dataset
from datasets.services import store_version
from preprocessing.services import enqueue, run_one

SOURCE_FILE = "https://storage.googleapis.com/clusterdata-2011-2/machine_events/part-00000-of-00001.csv.gz"
VERIFIED_SHA256 = "fc44b8d2b33a96a261382488789855be7a0ce338888c99930ff45cb592249664"
DATASET_NAME = "Google Borg 2011 machine events"
COLUMNS = ("trace_time_us", "machine_id", "event_type", "platform_id", "cpu_capacity_normalized", "ram_capacity_normalized")


def read_trace(path):
    with path.open("rb") as raw:
        original = raw.read(1024 * 1024 + 1)
    if len(original) > 1024 * 1024 or sha256(original).hexdigest() != VERIFIED_SHA256:
        raise CommandError("Choose the verified Google Borg 2011 machine-events file.")
    with gzip.GzipFile(fileobj=io.BytesIO(original)) as unpack:
        expanded = unpack.read(MAX_UPLOAD + 1)
    if len(expanded) > MAX_UPLOAD:
        raise CommandError("The expanded source file exceeds the workspace limit.")
    frame = pd.read_csv(io.BytesIO(expanded), header=None, names=COLUMNS, nrows=MAX_ROWS + 1,
                        dtype={"machine_id": "string", "platform_id": "string"})
    if frame.empty or len(frame) > MAX_ROWS or not frame["event_type"].dropna().isin([0, 1, 2]).all():
        raise CommandError("The trace does not match the documented machine-events table.")
    return original, frame


class Command(BaseCommand):
    help = "Register and optionally preprocess the verified official Google Borg machine-events file on disk."

    def add_arguments(self, parser):
        parser.add_argument("file", type=Path)
        parser.add_argument("--owner", required=True, help="Username of the public dataset's administrator.")
        parser.add_argument("--prepare", action="store_true", help="Run preprocessing for this version.")

    def handle(self, *args, **options):
        try:
            original, frame = read_trace(options["file"])
        except (OSError, ValueError) as exc:
            raise CommandError("Unable to read the source file.") from exc
        with transaction.atomic():
            owner = User.objects.select_for_update().filter(username=options["owner"], is_active=True, role="admin").first()
            if owner is None:
                raise CommandError("Choose an active administrator as the dataset owner.")
            dataset, _ = Dataset.objects.get_or_create(owner=owner, name=DATASET_NAME, scope=Dataset.Scope.PUBLIC)
            version = dataset.versions.filter(artifact__checksum=VERIFIED_SHA256).first()
            if version is None:
                try:
                    version = store_version(
                        None, dataset, frame, original=original, format_name="csv.gz",
                        source_url=SOURCE_FILE, license_name=GOOGLE_TRACE[2],
                        provenance={"notes": "Google Cluster Data 2011, machine_events. Official CSV.gz preserved. Header added for inspection. Timestamps are trace-relative microseconds. CPU and RAM are normalized capacity. Event codes 0, 1 and 2 denote ADD, REMOVE and UPDATE.", "publisher": GOOGLE_TRACE[1]},
                    )
                except DatasetError as exc:
                    raise CommandError(str(exc)) from exc
        self.stdout.write(f"Registered {version.record_count} source rows in version {version.version}.")
        if options["prepare"] and not version.jobs.filter(status="succeeded").exists():
            job = enqueue(None, version, {
                "timestamp": "trace_time_us", "timestamp_unit": "us", "entity": "machine_id",
                "numeric": ["cpu_capacity_normalized", "ram_capacity_normalized"], "missing": "preserve",
                "gap_seconds": 86400, "align_seconds": 0, "window": 3, "train_fraction": .7,
                "scale": True, "conversions": {}, "label": "",
            })
            run_one(job.pk)
            job.refresh_from_db()
            if job.status != "succeeded":
                raise CommandError(job.error or f"Preprocessing status: {job.status}")
            self.stdout.write(f"Prepared {job.report['after']['rows']} processed rows without a failure label.")
