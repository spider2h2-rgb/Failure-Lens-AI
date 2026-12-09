import hashlib
import importlib.util
import uuid
from datetime import timedelta
from time import perf_counter, process_time

import psutil
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from collector.schema import METRICS
from datasets.models import DatasetVersion
from monitoring.events import emit

from .artifacts import MAX_ARTIFACT_BYTES, signature_for
from .data import prepare
from .models import ModelArtifact, ModelVersion, TrainingJob
from .specs import MAX_ACTIVE_JOBS, TrainingError


def dependencies_ready(algorithm):
    required = ("torch", "sklearn") if algorithm == "lstm" else (
        ("xgboost", "sklearn", "joblib") if algorithm == "xgboost" else ("sklearn", "joblib")
    )
    return all(importlib.util.find_spec(package) is not None for package in required)


def visible_jobs(user):
    if user.is_platform_admin:
        return TrainingJob.objects.filter(dataset_version__dataset__scope="public")
    return TrainingJob.objects.filter(dataset_version__dataset__scope="personal", dataset_version__dataset__owner=user)


def visible_models(user):
    return ModelVersion.objects.filter(job__in=visible_jobs(user)).select_related("job", "job__dataset_version", "job__dataset_version__dataset")


@transaction.atomic
def enqueue(user, version, *, algorithm, task, config):
    from datasets.services import allowed_datasets
    from accounts.models import User

    User.objects.select_for_update().get(pk=user.pk)
    if not allowed_datasets(user).filter(pk=version.dataset_id).exists():
        raise TrainingError("This dataset is outside your workspace.")
    if not dependencies_ready(algorithm):
        raise TrainingError("Install the optional Phase 3 dependencies in the worker environment.")
    active = TrainingJob.objects.filter(state__in=("queued", "running"))
    if active.count() >= MAX_ACTIVE_JOBS or active.filter(requester=user).count() >= 3:
        raise TrainingError("The training queue is full. Wait for an active job to finish.")
    if active.filter(requester=user, dataset_version=version, task=task, algorithm=algorithm).exists():
        raise TrainingError("This configuration already has an active job for the selected version.")
    job = TrainingJob.objects.create(requester=user, dataset_version=version, algorithm=algorithm, task=task, config=config)
    version.training_status = "queued"
    version.save(update_fields=["training_status"])
    emit(user.pk, "Dataset registry", "Training queue", "training.queued", correlation_id=job.pk)
    return job


def safe_resource_budget():
    memory = psutil.virtual_memory()
    return memory.available >= 768 * 1024 * 1024 and memory.percent < 94 and psutil.cpu_percent(interval=.15) < 85


@transaction.atomic
def claim():
    now = timezone.now()
    jobs = TrainingJob.objects.select_for_update().filter(
        Q(state="queued") | Q(state="running", started_at__lt=now - timedelta(minutes=30))
    ).order_by("created_at")
    job = jobs.first()
    if job is None:
        return None
    job.state, job.stage, job.progress = "running", "Validating independent sessions", 10
    job.lease, job.started_at = uuid.uuid4(), now
    job.save(update_fields=["state", "stage", "progress", "lease", "started_at"])
    DatasetVersion.objects.filter(pk=job.dataset_version_id).update(training_status="running")
    emit(job.requester_id, "Training queue", "Training worker", "training.started", correlation_id=job.pk)
    return job


def train_one(*, resource_check=True):
    if not TrainingJob.objects.filter(state__in=("queued", "running")).exists():
        return False
    if resource_check and not safe_resource_budget():
        return False
    job = claim()
    if job is None:
        return False
    started, cpu_start = perf_counter(), process_time()
    process = psutil.Process()
    rss_before = process.memory_info().rss

    def progress(percent, stage, *, loss=None):
        if not TrainingJob.objects.filter(pk=job.pk, lease=job.lease, state="running").update(progress=percent, stage=stage):
            raise TrainingError("This training lease expired.")
        emit(job.requester_id, "Training worker", "Model registry", "training.progress",
             correlation_id=job.pk, progress=percent, loss=round(loss, 6) if loss is not None else None)

    try:
        if not dependencies_ready(job.algorithm):
            raise TrainingError("The worker is missing the selected engine dependencies.")
        schema, splits, groups = prepare(job.dataset_version, job.config, job.task)
        if job.algorithm == "lstm":
            from dl_engine.autoencoder import train

            payload, kind, report, fit = train(schema, splits, job.config, progress)
        else:
            from .classifiers import train

            payload, kind, report, fit = train(job.algorithm, schema, splits, job.config, progress)
        if len(payload) > MAX_ARTIFACT_BYTES:
            raise TrainingError("The trained artifact exceeds the model size budget.")
        report["independent_sessions"] = dict(zip(("train", "validation", "test"), groups))
        report["source_scope"] = job.dataset_version.dataset.scope
        report["training_resources"] = {
            "process_cpu_ms": round((process_time() - cpu_start) * 1000, 2),
            "start_rss_mib": round(rss_before / 1048576, 2),
            "end_rss_mib": round(process.memory_info().rss / 1048576, 2),
        }
        error = ""
    except TrainingError as exc:
        error = str(exc)[:240]
    except (ValueError, TypeError, ImportError, RuntimeError, OSError, KeyError, ArithmeticError):
        error = "The engine could not complete training with the selected data and settings."
    duration = (perf_counter() - started) * 1000
    with transaction.atomic():
        lock = TrainingJob.objects.select_for_update().filter(pk=job.pk, lease=job.lease, state="running").first()
        if lock is None:
            return True
        version = DatasetVersion.objects.select_for_update().select_related("dataset").get(pk=job.dataset_version_id)
        if not error:
            latest = ModelVersion.objects.filter(
                job__dataset_version=version, job__task=job.task, job__algorithm=job.algorithm
            ).aggregate(highest=Max("revision"))["highest"] or 0
            model = ModelVersion(
                job=job, revision=latest + 1, feature_schema=schema, evaluation=report, fit=fit,
                duration_ms=duration, artifact_format=kind, checksum=hashlib.sha256(payload).hexdigest(),
                live_compatible=(
                    version.dataset.scope == "personal" and version.dataset.device_id is not None
                    and set(schema["metrics"]) <= METRICS.keys() and job.config["timestamp_unit"] == "iso"
                ),
            )
            model.signature = signature_for(model)
            model.save()
            ModelArtifact.objects.create(version=model, payload=payload)
            emit(job.requester_id, "Held-out evaluation", "Model registry", "model.evaluated",
                 correlation_id=job.pk, version=model.revision, rows=len(splits[2].windows), duration_ms=duration)
        lock.state = "failed" if error else "completed"
        lock.error, lock.finished_at = error, timezone.now()
        lock.progress = lock.progress if error else 100
        lock.stage = "Training failed" if error else "Registered and awaiting approval"
        lock.save(update_fields=["state", "error", "finished_at", "progress", "stage"])
        version.training_status = lock.state
        version.save(update_fields=["training_status"])
        emit(job.requester_id, "Training worker", "Model registry", "training.finished", status=lock.state,
             correlation_id=job.pk, duration_ms=duration)
    return True
