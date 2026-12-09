"""Shared causal batch and feature transformation for observed telemetry."""

import numpy as np
import pandas as pd

from collector.schema import METRICS
from datasets.artifacts import DatasetError, quality_report

FEATURE_SCHEMA = 1
GAUGES = {
    "cpu_pct", "cpu_mhz", "ram_pct", "ram_available_bytes", "ram_used_bytes", "gpu_pct",
    "gpu_vram_used_bytes", "gpu_vram_free_bytes", "swap_used_bytes", "disk_free_bytes",
}
VARIATION = {"cpu_pct", "ram_pct", "disk_read_bps", "disk_write_bps", "net_recv_bps", "net_sent_bps"}
TREND = GAUGES | {
    "disk_read_bps", "disk_write_bps", "net_recv_bps", "net_sent_bps", "process_top10_ram_pct",
    "swap_in_bytes", "swap_out_bytes",
}


def _timestamp(series, unit):
    if unit == "iso":
        return pd.to_datetime(series, errors="coerce", utc=True, format="mixed")
    return pd.to_datetime(pd.to_numeric(series, errors="coerce"), utc=True, errors="coerce", unit=unit)


def _group(frame, name):
    if not name:
        return pd.Series(0, index=frame.index)
    values = frame[name].astype("string")
    groups = pd.factorize(values, use_na_sentinel=True)[0]
    # Untagged rows have no shared identity and never contribute to another history.
    return pd.Series(np.where(groups == -1, -np.arange(len(frame)) - 1, groups), index=frame.index)


def _percent_or_range(name, values):
    unit = METRICS.get(name)
    if unit == "%":
        return values.between(0, 100)
    if unit == "°C":
        return values.between(-100, 250)
    if unit:
        return values.ge(0) & values.le(1e19)
    return pd.Series(True, index=values.index)


def transform(frame, config, fitted=None):
    source = frame.copy()
    if fitted is not None:
        for name in fitted["numeric"]:
            if name not in source:
                source[name] = np.nan
    if any(column.startswith("fl_") for column in source.columns):
        raise DatasetError("Source columns starting with fl_ are reserved for generated features.")
    before = quality_report(source)
    data = source.drop_duplicates().reset_index(drop=True)
    timestamp = config.get("timestamp")
    entity = config.get("entity")
    label = config.get("label")
    conversions = config.get("conversions", {})
    invalid_timestamps = 0
    aligned_duplicates = 0
    if timestamp:
        parsed = _timestamp(data[timestamp], config.get("timestamp_unit", "iso"))
        invalid_timestamps = int(parsed.isna().sum())
        data = data.loc[parsed.notna()].copy()
        data[timestamp] = parsed.loc[data.index]
        if data.empty:
            raise DatasetError("The selected time column has no valid timestamps.")
        data = data.sort_values(timestamp, kind="stable")
        alignment = config["align_seconds"]
        if alignment:
            # Right-edge buckets ensure every value was available at the resulting timestamp.
            data[timestamp] = data[timestamp].dt.ceil(f"{alignment}s")
            keys = [timestamp] + ([entity] if entity else [])
            attributable = data.index if not entity else data.index[data[entity].notna()]
            repeated = data.loc[attributable].duplicated(keys, keep="last")
            aligned_duplicates = int(repeated.sum())
            data = data.drop(repeated.index[repeated])
    data = data.reset_index(drop=True)
    groups = _group(data, entity)
    if timestamp:
        times = data[timestamp]
        elapsed = times.groupby(groups).diff().dt.total_seconds()
        boundaries = elapsed.isna() | elapsed.le(0) | elapsed.gt(config["gap_seconds"])
        groups = boundaries.groupby(groups).cumsum().astype("string").radd(groups.astype("string") + "/")
        elapsed = times.groupby(groups).diff().dt.total_seconds()
        data["fl_workload_elapsed_s"] = (times - times.groupby(groups).transform("first")).dt.total_seconds()
    else:
        elapsed = pd.Series(np.nan, index=data.index)

    fit_count = max(1, int(len(data) * config["train_fraction"]))
    if fitted is not None:
        train = pd.Series(False, index=data.index)
        split_cutoff = fitted.get("train_cutoff")
    elif timestamp:
        split_cutoff = data[timestamp].iloc[fit_count - 1].isoformat()
        train = data[timestamp].le(pd.Timestamp(split_cutoff))
    else:
        split_cutoff = None
        train = pd.Series(np.arange(len(data)) < fit_count, index=data.index)
    data["fl_split"] = np.where(train, "train", "inference" if fitted is not None else "validation")

    fit = {"training_rows": int(train.sum()), "train_cutoff": split_cutoff, "outliers": {}, "scaling": {}}
    descriptions = {"fl_split": "Chronological split for fitting and validation."}
    if timestamp:
        descriptions["fl_workload_elapsed_s"] = "Seconds since the start of the current uninterrupted series."
    numeric = list(dict.fromkeys(config["numeric"] + list(conversions)))
    if not numeric:
        numeric = [
            name for name in source
            if name not in {entity, label, timestamp, "sequence", "schema_version"}
            and (name in METRICS or pd.api.types.is_numeric_dtype(source[name]))
            and not pd.api.types.is_bool_dtype(source[name])
        ][:24]
    if fitted is not None:
        numeric = fitted["numeric"]
    fit["numeric"] = numeric
    new_features = {}
    invalid_metrics = {}
    outlier_counts = {}
    window = config["window"]
    for original in numeric:
        spec = conversions.get(original)
        name = spec["metric"] if spec else original
        multiplier = spec["multiplier"] if spec else 1.0
        values = pd.to_numeric(data[original], errors="coerce").astype("float64") * multiplier
        valid = np.isfinite(values) & _percent_or_range(name, values)
        invalid_metrics[name] = int((data[original].notna() & ~valid).sum())
        values = values.where(valid)
        missing = values.isna()
        new_features[f"fl_missing_{name}"] = missing
        descriptions[f"fl_missing_{name}"] = "Source value was missing, invalid or physically out of range."
        if spec:
            new_features[f"fl_unit_{name}"] = values
            descriptions[f"fl_unit_{name}"] = f"Canonical value in {METRICS[name]}."
        else:
            data[name] = values
        if timestamp and config["missing"] == "forward" and name in GAUGES:
            last_measurement = times.where(values.notna()).groupby(groups).ffill()
            recent = (times - last_measurement).dt.total_seconds().le(config["gap_seconds"])
            values = values.groupby(groups).ffill().where(recent)
            data_name = f"fl_unit_{name}" if spec else name
            if spec:
                new_features[data_name] = values
            else:
                data[data_name] = values

        training_values = values.loc[train].dropna()
        bounds = fitted["outliers"].get(name) if fitted is not None else None
        if fitted is None and len(training_values) >= 4:
            q1, q3 = np.quantile(training_values, [0.25, 0.75])
            if q3 > q1:
                bounds = [float(q1 - 3 * (q3 - q1)), float(q3 + 3 * (q3 - q1))]
        if bounds:
            fit["outliers"][name] = bounds
            flags = values.notna() & ~values.between(*bounds)
            new_features[f"fl_outlier_{name}"] = flags
            descriptions[f"fl_outlier_{name}"] = "Outside the training interquartile envelope. Observation retained."
            outlier_counts[name] = int(flags.sum())

        if config["scale"]:
            scale = fitted["scaling"].get(name) if fitted is not None else None
            if fitted is None and len(training_values) > 1:
                spread = float(np.std(training_values))
                center = float(np.mean(training_values))
                if spread > 0 and np.isfinite([center, spread]).all():
                    scale = [center, spread]
            if scale:
                fit["scaling"][name] = scale
                new_features[f"fl_z_{name}"] = (values - scale[0]) / scale[1]
                descriptions[f"fl_z_{name}"] = "Standard score using mean and deviation fitted on training rows."

        if timestamp and (name in TREND or name not in METRICS):
            by_group = values.groupby(groups, sort=False)
            rolling = by_group.rolling(window, min_periods=2)
            average = rolling.mean().droplevel(0).reindex(values.index)
            features = {
                f"fl_mean_{name}": (average,
                                   f"Rolling mean over the last {window} observations."),
                f"fl_rate_{name}": (by_group.diff() / elapsed, "Change per second from the preceding observation."),
                f"fl_lag1_{name}": (by_group.shift(1), "Value in the previous observation in the current window."),
                f"fl_lag{window - 1}_{name}": (by_group.shift(window - 1), "Value at the start of the trailing window."),
            }
            if name in VARIATION or name not in METRICS:
                features[f"fl_std_{name}"] = (
                    rolling.std().droplevel(0).reindex(values.index),
                    f"Rolling standard deviation over the last {window} observations.",
                )
            if name in {"cpu_pct", "ram_pct", "gpu_pct", "ram_used_bytes"}:
                features[f"fl_recovery_{name}"] = (
                    -(by_group.diff() / elapsed).clip(upper=0), "Magnitude of a measured decrease per second.",
                )
            for feature, (series, detail) in features.items():
                new_features[feature] = series.replace([np.inf, -np.inf], np.nan)
                descriptions[feature] = detail

    if new_features:
        data = pd.concat([data, pd.DataFrame(new_features, index=data.index)], axis=1)
    report = {
        "before": before, "after": quality_report(data), "invalid_timestamps": invalid_timestamps,
        "aligned_duplicates": aligned_duplicates, "invalid_metrics": invalid_metrics,
        "outliers": outlier_counts, "training_rows": int(train.sum()), "generated_features": len(descriptions),
    }
    return data, fit if fitted is None else fitted, report, descriptions
