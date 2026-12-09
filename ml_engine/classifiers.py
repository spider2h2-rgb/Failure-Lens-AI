from io import BytesIO

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

from .data import feature_names, window_features
from .evaluation import best_cutoff, clocked_scores, metrics


def _logits(scores):
    scores = np.clip(scores, 1e-6, 1 - 1e-6)
    return np.log(scores / (1 - scores)).reshape(-1, 1)


def _calibrated(model, raw):
    if model is None:
        return raw
    return model.predict_proba(_logits(raw))[:, 1]


def scores(bundle, windows):
    features = bundle["scaler"].transform(window_features(windows))
    raw = bundle["classifier"].predict_proba(features)[:, 1]
    return _calibrated(bundle["calibrator"], raw)


def contribution(bundle, schema, windows):
    raw = window_features(windows)
    features = bundle["scaler"].transform(raw)
    model = bundle["classifier"]
    if bundle["algorithm"] == "xgboost":
        from xgboost import DMatrix

        influence = model.get_booster().predict(DMatrix(features), pred_contribs=True)[0, :-1]
        method = "TreeSHAP raw log-odds"
    else:
        base = float(_calibrated(bundle["calibrator"], model.predict_proba(features)[:, 1])[0])
        alternatives = np.repeat(features, features.shape[1], axis=0)
        indices = np.arange(features.shape[1])
        alternatives[indices, indices] = 0
        influence = base - _calibrated(bundle["calibrator"], model.predict_proba(alternatives)[:, 1])
        method = "Contribution by replacement with training mean"
    ranking = np.argsort(abs(influence))[::-1][:6]
    names = feature_names(schema)
    return [
        {
            "feature": names[index],
            "value": round(float(raw[0, index]), 4),
            "contribution": float(influence[index]),
            "method": method,
        }
        for index in ranking
    ]


def make_classifier(algorithm, config):
    if algorithm == "xgboost":
        from xgboost import XGBClassifier

        return XGBClassifier(
            n_estimators=config["trees"], max_depth=config["depth"], learning_rate=.08,
            tree_method="hist", n_jobs=1, random_state=81, eval_metric="logloss",
        )
    if algorithm == "random_forest":
        return RandomForestClassifier(
            n_estimators=config["trees"], max_depth=config["depth"], min_samples_leaf=2,
            class_weight="balanced_subsample", n_jobs=1, random_state=81,
        )
    if algorithm == "logistic_regression":
        return LogisticRegression(max_iter=500, class_weight="balanced", random_state=81)
    return DecisionTreeClassifier(max_depth=1, min_samples_leaf=2, class_weight="balanced", random_state=81)


def train(algorithm, schema, data, config, progress):
    train_set, validation, test = data
    numeric = window_features(train_set.windows)
    scaler = StandardScaler().fit(numeric)
    progress(30, "Fitting classifier")
    classifier = make_classifier(algorithm, config)
    classifier.fit(scaler.transform(numeric), train_set.labels)
    validation_raw = classifier.predict_proba(scaler.transform(window_features(validation.windows)))[:, 1]
    progress(62, "Validation and calibration")
    calibrated = min(np.bincount(validation.labels)) >= 4 and np.unique(validation_raw).size > 1
    calibrator = LogisticRegression(random_state=81).fit(_logits(validation_raw), validation.labels) if calibrated else None
    bundle = {"classifier": classifier, "scaler": scaler, "calibrator": calibrator, "algorithm": algorithm}
    validation_score = _calibrated(calibrator, validation_raw)
    cutoff = best_cutoff(validation.labels, validation_score)
    progress(76, "Evaluating held-out sessions")
    held_out = scores(bundle, test.windows)
    _, timing = clocked_scores(lambda windows: scores(bundle, windows), test.windows, max_rows=128)
    result = {
        "validation": metrics(validation.labels, validation_score, cutoff, calibrated=calibrated,
                              lead_seconds=validation.lead_seconds, seconds=validation.monitored_seconds),
        "test": metrics(test.labels, held_out, cutoff, calibrated=calibrated, lead_seconds=test.lead_seconds,
                        seconds=test.monitored_seconds),
        "latency": timing, "calibrated": calibrated, "decision_threshold": cutoff,
    }
    if algorithm != "threshold":
        baseline = make_classifier("threshold", config)
        baseline.fit(scaler.transform(numeric), train_set.labels)
        base_validation = baseline.predict_proba(scaler.transform(window_features(validation.windows)))[:, 1]
        base_cutoff = best_cutoff(validation.labels, base_validation)
        base_test = baseline.predict_proba(scaler.transform(window_features(test.windows)))[:, 1]
        result["threshold_baseline"] = metrics(test.labels, base_test, base_cutoff, seconds=test.monitored_seconds,
                                               lead_seconds=test.lead_seconds)
    output = BytesIO()
    joblib.dump(bundle, output, compress=3)
    return output.getvalue(), "joblib", result, {}
