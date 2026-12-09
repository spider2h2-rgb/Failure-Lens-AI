import pandas as pd

from django.db.models import Q
from django.utils import timezone

from datasets.artifacts import MAX_ROWS, DatasetError, telemetry_rows

WORKLOADS = (
    ("idle", "Idle baseline"), ("browsing", "Browsing"), ("coding", "Coding"), ("gaming", "Gaming"),
    ("ollama", "Ollama"), ("multitasking", "Multitasking"), ("ml_training", "Machine learning training"),
    ("dl_training", "Deep learning training"), ("app_start", "Application startup"),
    ("app_stop", "Application shutdown"), ("recovery", "Recovery"), ("other", "Other"),
)


def capture_frame(session):
    spans = list(session.spans.all())
    if not spans:
        raise DatasetError("This session has no recording intervals.")
    now = timezone.now()
    ranges = Q()
    for span in spans:
        ranges |= Q(observed_at__gte=span.started_at, observed_at__lt=span.ended_at or now)
    rows = list(session.device.readings.filter(ranges).order_by("observed_at", "pk")[:MAX_ROWS + 1])
    if not rows:
        raise DatasetError("This session has no accepted samples yet.")
    if len(rows) > MAX_ROWS:
        raise DatasetError("This session exceeds 50,000 samples. Use a shorter collection interval.")
    flat = telemetry_rows(rows)
    position = 0
    for reading, record in zip(rows, flat, strict=True):
        while spans[position].ended_at and reading.observed_at >= spans[position].ended_at:
            position += 1
        span = spans[position]
        record["workload_context"] = span.workload
        record["workload_notes"] = span.notes
        record["workload_elapsed_s"] = (reading.observed_at - span.started_at).total_seconds()
    return pd.DataFrame(flat)
