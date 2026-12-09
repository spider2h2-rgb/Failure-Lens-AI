import json
from datetime import datetime, timedelta
from uuid import UUID

from django.utils import timezone

from collector.schema import ARRAYS, GPU_FIELDS, MAX_BATCH, MAX_PAYLOAD, METRICS, PROCESS_FIELDS, UNITS, VERSION, valid_metric, valid_number


class InvalidSample(ValueError):
    pass


def _time(value):
    try:
        result = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise InvalidSample("An ISO 8601 timestamp is required.") from exc
    if result.utcoffset() is None:
        raise InvalidSample("A timestamp must include a timezone offset.")
    return result


def _text(value, bound):
    return isinstance(value, str) and len(value) <= bound and all(character.isprintable() for character in value)


def _table(name, rows):
    if not isinstance(rows, list) or len(rows) > (16 if name == "gpus" else 20):
        return False
    for row in rows:
        if not isinstance(row, dict):
            return False
        if name == "gpus":
            if not {"index", "name"} <= row.keys() <= GPU_FIELDS or not _text(row["name"], 100):
                return False
            if type(row["index"]) is not int or not 0 <= row["index"] < 256:
                return False
            if any(not valid_metric(key, value) for key, value in row.items() if key in METRICS):
                return False
        else:
            if not {"pid", "name", "cpu_pct", "ram_bytes", "created_at", "status"} <= row.keys() <= PROCESS_FIELDS:
                return False
            if type(row["pid"]) is not int or not 0 <= row["pid"] <= 2**32 or not _text(row["name"], 100) or not _text(row["status"], 32):
                return False
            _time(row["created_at"])
            if not valid_number(row["ram_bytes"]) or not valid_number(row.get("gpu_vram_bytes", 0)):
                return False
            if row["cpu_pct"] is not None and not valid_number(row["cpu_pct"], 0, 25600):
                return False
    return True


def read_batch(stream, now=None):
    body = stream.read(MAX_PAYLOAD + 1) if stream else b""
    if len(body) > MAX_PAYLOAD:
        raise InvalidSample("The telemetry batch exceeds the size limit.")
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InvalidSample("Invalid JSON body.") from exc
    if not isinstance(payload, dict) or payload.keys() != {"samples"}:
        raise InvalidSample("Provide a samples array.")
    samples = payload["samples"]
    if not isinstance(samples, list) or len(samples) > MAX_BATCH:
        raise InvalidSample("Too many samples in the batch.")
    now = now or timezone.now()
    accepted = []
    for sample in samples:
        accepted.append(validate_sample(sample, now))
    return accepted


def validate_sample(sample, now=None):
    if not isinstance(sample, dict) or sample.keys() != {
        "stream_id", "sequence", "observed_at", "schema_version", "metrics", "available", "units",
    }:
        raise InvalidSample("A sample does not match the telemetry schema.")
    try:
        stream_id = UUID(sample["stream_id"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise InvalidSample("Invalid stream identifier.") from exc
    sequence = sample["sequence"]
    if type(sequence) is not int or not 1 <= sequence <= 2**63 - 1:
        raise InvalidSample("Invalid sequence number.")
    if type(sample["schema_version"]) is not int or sample["schema_version"] != VERSION:
        raise InvalidSample("Unsupported telemetry schema version.")
    observed = _time(sample["observed_at"])
    if now is not None:
        try:
            valid = now - timedelta(days=2) <= observed <= now + timedelta(seconds=90)
        except (ValueError, OverflowError):
            valid = False
        if not valid:
            raise InvalidSample("Sample is outside the accepted time window.")
    metrics = sample["metrics"]
    if not isinstance(metrics, dict) or not metrics or metrics.keys() - UNITS.keys():
        raise InvalidSample("Unsupported telemetry metric.")
    if not isinstance(sample["available"], list) or sorted(metrics) != sample["available"]:
        raise InvalidSample("Sensor availability must match the measured metrics.")
    if sample["units"] != {key: UNITS[key] for key in metrics}:
        raise InvalidSample("Metric units do not match the schema.")
    for metric, value in metrics.items():
        if metric in METRICS:
            valid = valid_metric(metric, value)
        elif metric == "cpu_cores_pct":
            valid = isinstance(value, list) and len(value) <= 256 and all(valid_number(item, 0, 100) for item in value)
        else:
            valid = _table(metric, value)
        if not valid:
            raise InvalidSample(f"Invalid value for {metric}.")
    return {**sample, "stream_id": stream_id, "observed_at": observed}
