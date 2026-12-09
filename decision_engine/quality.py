from collections import defaultdict

from .models import Prediction


def monitored_quality(devices):
    reviewed = Prediction.objects.filter(
        device__in=devices, verified_outcome__isnull=False, predicted_positive__isnull=False, ml_model__isnull=False,
    ).select_related("device", "ml_model__job").order_by("-outcome_reviewed_at")[:1000]
    reports = defaultdict(lambda: [None, None, 0, 0, 0, 0])
    for record in reviewed:
        row = reports[(record.device_id, record.ml_model_id)]
        row[0], row[1] = record.device, record.ml_model
        row[2 + int(record.verified_outcome) * 2 + int(record.predicted_positive)] += 1
    result = []
    for device, model, tn, fp, fn, tp in reports.values():
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        source = model.evaluation.get("test", {})
        count = tn + fp + fn + tp
        status = "Collecting reviewed outcomes"
        if count >= 20 and precision is not None and recall is not None:
            status = "Review observed performance" if (
                precision + .15 < source.get("precision", 0) or recall + .15 < source.get("recall", 0)
            ) else "Within review margin"
        result.append({
            "device": device, "model": model, "count": count, "precision": precision, "recall": recall, "status": status,
            "baseline_precision": source.get("precision"), "baseline_recall": source.get("recall"),
        })
    return result
