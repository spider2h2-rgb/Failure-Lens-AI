"""Single causal window contract for offline training and live decisions."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from collector.schema import METRICS
from datasets.artifacts import read_parquet

from .specs import FEATURE_SCHEMA, MAX_WINDOWS_PER_SPLIT, MIN_WINDOWS_PER_SPLIT, TrainingError


@dataclass
class Examples:
    windows: np.ndarray
    labels: np.ndarray
    lead_seconds: np.ndarray
    monitored_seconds: float
    observed_seconds: np.ndarray
    segment_ids: np.ndarray


def _timestamps(values, unit):
    parsed = (
        pd.to_datetime(values, utc=True, format="mixed", errors="coerce")
        if unit == "iso"
        else pd.to_datetime(pd.to_numeric(values, errors="coerce"), utc=True, unit=unit, errors="coerce")
    )
    return parsed.dt.as_unit("ns")


def physical_values(frame, names):
    matrix = frame.reindex(columns=names).apply(pd.to_numeric, errors="coerce").to_numpy(dtype=np.float64, na_value=np.nan, copy=True)
    for column, name in enumerate(names):
        values = matrix[:, column]
        unit = METRICS.get(name)
        if unit == "%":
            values[(values < 0) | (values > 100)] = np.nan
        elif unit == "°C":
            values[(values < -100) | (values > 250)] = np.nan
        elif unit:
            values[values < 0] = np.nan
    return matrix


def eligible_steps(seconds, schema):
    deltas = np.diff(seconds)
    interval = schema["cadence_seconds"]
    tolerance = max(1.0, interval * .55)
    return (deltas > 0) & (deltas <= schema["gap_seconds"]) & (abs(deltas - interval) <= tolerance)


def latest_window(readings, schema):
    if len(readings) != schema["window"]:
        raise TrainingError("Waiting for a complete telemetry window.")
    if len({row.stream_id for row in readings}) != 1:
        raise TrainingError("The collector restarted within this window.")
    times = np.array([row.observed_at.timestamp() for row in readings])
    if not eligible_steps(times, schema).all():
        raise TrainingError("The sample cadence does not match the selected model.")
    values = physical_values(pd.DataFrame([row.metrics for row in readings]), schema["metrics"])
    if not np.isfinite(values).all():
        raise TrainingError("Required measurements are unavailable in this window.")
    return values[np.newaxis, :, :], times


def window_features(windows):
    return np.stack(
        (windows[:, -1, :], windows.mean(axis=1), windows.std(axis=1), windows[:, -1, :] - windows[:, 0, :]), axis=2
    ).reshape(len(windows), -1)


def feature_names(schema):
    return [f"{name}.{stat}" for name in schema["metrics"] for stat in ("last", "mean", "std", "change")]


def session_splits(frame, config):
    groups = frame.groupby(config["session"], sort=False).agg(begin=("_time", "min"), end=("_time", "max"))
    groups = groups.sort_values(["begin", "end"], kind="stable")
    count = len(groups)
    if count < 3:
        raise TrainingError("Supply at least three independently recorded sessions with distinct session IDs.")
    train_end = max(1, min(count - 2, int(count * .6)))
    validation_end = max(train_end + 1, min(count - 1, int(count * .8)))
    partitions = (groups.iloc[:train_end], groups.iloc[train_end:validation_end], groups.iloc[validation_end:])
    for previous, following in zip(partitions, partitions[1:]):
        if previous["end"].max() >= following["begin"].min():
            raise TrainingError("Chronological split boundaries overlap. Keep related or overlapping sessions in the same group.")
    return [segment.index.tolist() for segment in partitions]


def _windows(frame, config, schema, task):
    count = schema["window"]
    samples, targets, leads, observations, segment_ids = [], [], [], [], []
    monitored_seconds = 0.
    segment_id = 0
    for _, recording in frame.groupby([config["session"], config["entity"]], sort=False):
        recording = recording.sort_values("_time", kind="stable")
        times = recording["_time"].array.asi8 / 1e9
        values = physical_values(recording, schema["metrics"])
        labels = recording[config["label"]].astype("string")
        positive = labels.eq(str(config["positive"])).fillna(False).to_numpy(dtype=bool)
        missing = labels.isna().to_numpy()
        separators = np.flatnonzero(~eligible_steps(times, schema)) + 1
        for segment in np.split(np.arange(len(times)), separators):
            if len(segment) < count:
                continue
            segment_id += 1
            segment_start, segment_end = int(segment[0]), int(segment[-1])
            monitored_seconds += times[segment_end] - times[segment_start]
            for stop in range(segment_start + count - 1, segment_end + 1):
                start = stop - count + 1
                window = values[start:stop + 1]
                if not np.isfinite(window).all() or missing[stop]:
                    continue
                lead = np.nan
                if task == "normal_anomaly":
                    if missing[start:stop + 1].any():
                        continue
                    target = positive[start:stop + 1].all()
                elif task == "normal_workload":
                    if missing[start:stop + 1].any() or np.any(positive[start:stop + 1] != positive[stop]):
                        continue
                    target = positive[stop]
                else:
                    deadline = times[stop] + config["horizon_seconds"]
                    if positive[stop] or times[segment_end] < deadline:
                        continue
                    end = min(segment_end + 1, int(np.searchsorted(times, deadline, side="right")))
                    if end <= stop + 1 or missing[stop + 1:end].any():
                        continue
                    future = np.flatnonzero(positive[stop + 1:end])
                    target = bool(len(future))
                    if target:
                        lead = times[stop + 1 + future[0]] - times[stop]
                samples.append(window)
                targets.append(int(target))
                leads.append(lead)
                observations.append(times[stop])
                segment_ids.append(segment_id)
                if len(samples) >= MAX_WINDOWS_PER_SPLIT:
                    return Examples(np.asarray(samples), np.asarray(targets), np.asarray(leads), monitored_seconds,
                                    np.asarray(observations), np.asarray(segment_ids))
    return Examples(np.asarray(samples), np.asarray(targets), np.asarray(leads), monitored_seconds,
                    np.asarray(observations), np.asarray(segment_ids))


def prepare(version, config, task):
    if not config.get("verified"):
        raise TrainingError("Confirm provenance and independent outcome labels before training.")
    frame = read_parquet(version.artifact.parquet_bytes)
    names = config["metrics"]
    required = [config["session"], config["entity"], config["timestamp"], config["label"]]
    if len(set(required)) != 4 or set(names) & set(required):
        raise TrainingError("Select separate identity, time, label and measurement columns.")
    if not names or len(set(names)) != len(names) or not set([*required, *names]) <= set(frame.columns):
        raise TrainingError("The configuration does not match the available source columns.")
    if config["label"] != version.label_column:
        raise TrainingError("Training requires the independent label recorded on this dataset version.")
    frame = frame[[*required, *names]].drop_duplicates().copy()
    frame["_time"] = _timestamps(frame[config["timestamp"]], config["timestamp_unit"])
    frame = frame.dropna(subset=["_time", config["session"], config["entity"]])
    if frame.duplicated([config["entity"], "_time"], keep=False).any():
        raise TrainingError("An entity has ambiguous duplicate timestamps. Resolve the source duplicates first.")
    if config["label"] == "workload_context" and task != "normal_workload":
        raise TrainingError("Workload labels can train a context classifier. Degradation and anomaly tasks require independently reviewed outcomes.")
    if task not in {"normal_workload", "normal_anomaly"} and frame[config["label"]].nunique(dropna=True) > 2:
        raise TrainingError("Choose a binary independent label for this task.")
    if task not in {"normal_workload", "normal_anomaly"} and config["horizon_seconds"] < config["cadence_seconds"]:
        raise TrainingError("The prediction horizon must be at least one sampling interval.")
    schema = {
        "version": FEATURE_SCHEMA, "metrics": names, "gap_seconds": config["gap_seconds"],
        "cadence_seconds": config["cadence_seconds"], "window": config["window"],
        "feature_names": feature_names({"metrics": names}),
    }
    sessions = session_splits(frame, config)
    data = [_windows(frame[frame[config["session"]].isin(keys)], config, schema, task) for keys in sessions]
    for role, values in zip(("Training", "Validation", "Test"), data):
        if len(values.windows) < MIN_WINDOWS_PER_SPLIT:
            raise TrainingError(f"{role} needs at least {MIN_WINDOWS_PER_SPLIT} complete windows at the selected cadence.")
        if task != "normal_anomaly" and np.unique(values.labels).size != 2:
            raise TrainingError(f"{role} must contain both independent outcome classes.")
    return schema, data, [len(keys) for keys in sessions]
