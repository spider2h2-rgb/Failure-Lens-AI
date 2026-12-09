import hashlib
import json
from functools import lru_cache
from io import BytesIO

from django.core import signing

from .specs import TrainingError

MAX_ARTIFACT_BYTES = 16 * 1024 * 1024


def _integrity_manifest(version):
    return json.dumps({
        "model": str(version.pk), "job": str(version.job_id), "algorithm": version.job.algorithm,
        "format": version.artifact_format, "hash": version.checksum, "schema": version.feature_schema,
        "fit": version.fit, "task": version.job.task, "config": version.job.config,
        "evaluation": version.evaluation, "live_compatible": version.live_compatible,
    }, sort_keys=True, separators=(",", ":"), allow_nan=False)


def signature_for(version):
    return signing.Signer(salt="failurelens:model-artifact:v1").sign(_integrity_manifest(version)).rsplit(":", 1)[1]


def verify_metadata(version):
    token = _integrity_manifest(version) + ":" + version.signature
    try:
        signing.Signer(salt="failurelens:model-artifact:v1").unsign(token)
    except signing.BadSignature as exc:
        raise TrainingError("Model artifact metadata failed integrity verification.") from exc


def verify_payload(version, payload):
    verify_metadata(version)
    if len(payload) > MAX_ARTIFACT_BYTES or hashlib.sha256(payload).hexdigest() != version.checksum:
        raise TrainingError("Model artifact content failed integrity verification.")


@lru_cache(maxsize=8)
def _load(identifier, signature, checksum):
    from .models import ModelVersion

    version = ModelVersion.objects.select_related("job").get(pk=identifier, checksum=checksum, signature=signature)
    payload = bytes(version.artifact.payload)
    verify_payload(version, payload)
    if version.artifact_format == "torch" and version.job.algorithm == "lstm":
        from dl_engine.autoencoder import load_weights

        return load_weights(payload, version.fit)
    if version.artifact_format == "joblib" and version.job.algorithm in {
        "xgboost", "random_forest", "logistic_regression", "threshold",
    }:
        import joblib

        return joblib.load(BytesIO(payload))
    raise TrainingError("Unexpected model artifact format.")


def load_model(version):
    verify_metadata(version)
    return _load(version.pk, version.signature, version.checksum)
