from math import isfinite
from time import perf_counter
from uuid import uuid4

from .models import PipelineEvent

SAFE_FIELDS = {
    "received", "stored", "duplicates", "schema_version", "rows", "features", "version",
    "action", "seconds", "interval_seconds", "error_code", "online", "progress", "loss", "tool",
    "state", "condition", "probability", "confidence", "horizon_seconds", "anomaly_score",
    "reconstruction_error", "ml_status", "dl_status", "agent_status", "affected_metrics",
    "tool_status", "decision", "reason", "cpu_pct", "ram_pct", "gpu_pct", "swap_used_bytes",
    "payload_bytes", "error", "cause", "missing_cells", "outliers", "skipped",
}


def _sanitize_scalar(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return round(value, 4) if isfinite(value) else None
    if isinstance(value, str):
        return "".join(ch for ch in value if ch.isprintable())[:160]
    return None


def _sanitize_preview(value):
    if isinstance(value, (list, tuple)):
        cleaned = []
        for item in value[:8]:
            scalar = _sanitize_scalar(item)
            if scalar is not None:
                cleaned.append(scalar)
        return cleaned
    return _sanitize_scalar(value)


def event_record(owner_id, source, destination, stage, *, device_id=None, correlation_id=None,
                 parent_event_id=None, model_version="", status="success", duration_ms=0, event_id=None, **preview):
    clean_preview = {}
    for key, value in preview.items():
        if key in SAFE_FIELDS:
            sanitized = _sanitize_preview(value)
            if sanitized is not None:
                clean_preview[key] = sanitized
    return PipelineEvent(
        id=event_id or uuid4(),
        owner_id=owner_id, device_id=device_id, correlation_id=correlation_id or uuid4(),
        parent_event_id=parent_event_id,
        source=source, destination=destination, stage=stage, status=status,
        duration_ms=round(duration_ms, 2),
        model_version=str(model_version or "")[:80],
        preview=clean_preview,
    )


def emit(owner_id, source, destination, stage, **kwargs):
    event = event_record(owner_id, source, destination, stage, **kwargs)
    event.save()
    return event


def request_event(request, stage, *, device_id=None, **preview):
    return emit(
        request.user.pk, "Browser", "Django", stage, device_id=device_id,
        correlation_id=request.request_id, duration_ms=(perf_counter() - request.started_at) * 1000,
        **preview,
    )
