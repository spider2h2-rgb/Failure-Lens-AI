import numpy as np

from .artifacts import load_model
from .data import prepare, window_features
from .evaluation import best_cutoff, metrics
from .specs import TrainingError


def evaluate(ml, dl):
    from decision_engine.policy import Evidence, decide, request_dl
    from dl_engine.autoencoder import errors
    from .classifiers import make_classifier, scores

    ml_source, dl_source = ml.job.dataset_version, dl.job.dataset_version
    if (
        ml.job.algorithm == "lstm" or dl.job.algorithm != "lstm" or ml.job.task == "normal_workload"
        or ml_source.dataset_id != dl_source.dataset_id or ml.feature_schema != dl.feature_schema
        or ml_source.artifact.checksum != dl_source.artifact.checksum
        or any(ml.job.config[key] != dl.job.config[key] for key in ("session", "entity", "timestamp", "timestamp_unit"))
    ):
        raise TrainingError("Use a predictive classifier and LSTM with identical source records, split keys and window schema.")
    _, splits, _ = prepare(ml_source, ml.job.config, ml.job.task)
    test = splits[2]
    windows = test.windows[:512]
    labels = test.labels[:len(windows)]
    if np.unique(labels).size < 2:
        raise TrainingError("The bounded replay subset needs both independently observed outcome classes.")
    bundle = load_model(ml)
    base = scores(bundle, windows)
    sequence_error = errors(load_model(dl), windows, dl.fit).mean(axis=1)
    anomaly = sequence_error >= dl.fit["threshold"]
    cutoff = ml.evaluation["decision_threshold"]
    calibrated = ml.evaluation["calibrated"]
    selected, adaptive = [], []
    streak = 0
    last_segment, last_dl = None, float("-inf")
    for index, value in enumerate(base):
        segment, timestamp = test.segment_ids[index], test.observed_seconds[index]
        if segment != last_segment:
            streak, last_dl, last_segment = 0, float("-inf"), segment
        signal = Evidence(available=True, positive=value >= cutoff, calibrated=calibrated, margin=abs(value - cutoff))
        check = request_dl(signal, due=timestamp - last_dl >= 300)
        selected.append(check)
        if check:
            last_dl = timestamp
            signal = Evidence(available=True, positive=signal.positive, calibrated=calibrated, margin=signal.margin,
                              unusual=bool(anomaly[index]), temporal_available=True)
            streak = streak + 1 if signal.unusual else 0
        state, _ = decide(signal, streak=streak)
        adaptive.append(state in {"Critical", "High Risk", "Investigation Required"})
    result = [
        ("ML only", metrics(labels, base, cutoff, calibrated=calibrated), 0),
        ("DL only", metrics(labels, sequence_error, dl.fit["threshold"]), len(windows)),
        ("Adaptive ML and DL", metrics(labels, np.asarray(adaptive, dtype=int), .5), sum(selected)),
    ]
    train_set, validation = splits[:2]
    transformer = bundle["scaler"]
    baseline = make_classifier("threshold", ml.job.config)
    baseline.fit(transformer.transform(window_features(train_set.windows)), train_set.labels)
    validation_score = baseline.predict_proba(transformer.transform(window_features(validation.windows)))[:, 1]
    test_score = baseline.predict_proba(transformer.transform(window_features(windows)))[:, 1]
    baseline_cutoff = best_cutoff(validation.labels, validation_score)
    result.insert(0, ("Threshold baseline", metrics(labels, test_score, baseline_cutoff), 0))
    result[-1][1]["pr_auc"] = None
    result.append(("Adaptive with investigation routing", result[-1][1], sum(selected)))
    return {"rows": result, "candidate_investigations": sum(adaptive), "windows": len(windows)}
