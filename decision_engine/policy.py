from dataclasses import dataclass


@dataclass(frozen=True)
class Evidence:
    available: bool = False
    positive: bool = False
    calibrated: bool = False
    margin: float = 0.
    unusual: bool = False
    drift: bool = False
    physical_critical: bool = False
    stale: bool = False
    workload_only: bool = False
    temporal_available: bool = False


def request_dl(signal, *, due=False, critical=False):
    return critical or due or not signal.available or not signal.calibrated or signal.positive or signal.margin < .15 or signal.drift


def decide(signal, *, streak):
    if signal.stale:
        return "Insufficient Data", ["The latest telemetry is stale or the device is disconnected."]
    if signal.physical_critical:
        return "Critical", ["Two recent measurements breached the owner-reviewed available memory floor."]
    if signal.workload_only and not signal.unusual:
        return "Observe", ["The classifier estimates workload context. Health requires separate evidence."]
    if signal.unusual and signal.positive and signal.calibrated:
        return "High Risk", ["Calibrated model risk and unusual temporal evidence agree."]
    if signal.positive and signal.calibrated and signal.margin >= .20 and not signal.workload_only:
        return "High Risk", ["The calibrated score exceeds its validation decision threshold by a wide margin."]
    if signal.unusual and streak >= 2:
        return "Investigation Required", ["Unusual reconstruction error persisted across consecutive inference cycles."]
    if signal.unusual or signal.positive or signal.drift:
        evidence = []
        if signal.unusual:
            evidence.append("Temporal reconstruction exceeded the normal validation threshold.")
        if signal.positive:
            evidence.append("Classifier output crossed its validation threshold.")
        if signal.drift:
            evidence.append("A recent window fell outside the owner's reviewed normal baseline.")
        return "Suspicious", evidence
    if not signal.available:
        return "Observe" if signal.temporal_available else "Insufficient Data", ["A validated live classifier is unavailable."]
    if not signal.calibrated or signal.margin < .15:
        return "Uncertain", ["The classifier has limited calibration support or is near its decision threshold."]
    return "Healthy", ["The validated classifier is below its escalation threshold on the available telemetry."]
