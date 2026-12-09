from time import perf_counter

import numpy as np
from sklearn.metrics import accuracy_score, average_precision_score, brier_score_loss, confusion_matrix, precision_recall_fscore_support


def clocked_scores(predict, windows, max_rows=500):
    scores, timings = [], []
    for window in windows[:max_rows]:
        started = perf_counter()
        scores.append(float(predict(window[np.newaxis, ...])[0]))
        timings.append((perf_counter() - started) * 1000)
    return np.asarray(scores), {
        "median_ms": round(float(np.median(timings)), 4),
        "p95_ms": round(float(np.quantile(timings, .95)), 4),
        "p99_ms": round(float(np.quantile(timings, .99)), 4),
        "samples": len(timings),
    }


def metrics(labels, scores, cutoff, *, calibrated=False, lead_seconds=None, seconds=0):
    labels, scores = np.asarray(labels), np.asarray(scores)
    predicted = scores >= cutoff
    tn, fp, fn, tp = confusion_matrix(labels, predicted, labels=[0, 1]).ravel()
    precision, recall, f1, _ = precision_recall_fscore_support(labels, predicted, average="binary", zero_division=0)
    lead = np.asarray(lead_seconds)[predicted & (labels == 1)] if lead_seconds is not None else np.array([])
    lead = lead[np.isfinite(lead)]
    return {
        "windows": len(labels), "positives": int(np.sum(labels)), "accuracy": float(accuracy_score(labels, predicted)),
        "precision": float(precision), "recall": float(recall), "f1": float(f1),
        "confusion_matrix": [[int(tn), int(fp)], [int(fn), int(tp)]],
        "pr_auc": float(average_precision_score(labels, scores)) if np.unique(labels).size == 2 else None,
        "false_positive_rate": float(fp / (fp + tn)) if fp + tn else None,
        "false_alert_windows_per_hour": float(fp * 3600 / seconds) if seconds > 0 else None,
        "median_correct_window_lead_s": float(np.median(lead)) if len(lead) else None,
        "brier": float(brier_score_loss(labels, scores)) if calibrated else None,
    }


def best_cutoff(labels, probabilities):
    from sklearn.metrics import precision_recall_curve

    precision, recall, thresholds = precision_recall_curve(labels, probabilities)
    denominator = precision[:-1] + recall[:-1]
    scores = np.divide(2 * precision[:-1] * recall[:-1], denominator, out=np.zeros_like(denominator), where=denominator > 0)
    indices = np.flatnonzero(scores == scores.max())
    return float(thresholds[indices[-1]])
