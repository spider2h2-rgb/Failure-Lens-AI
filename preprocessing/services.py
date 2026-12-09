from datetime import timedelta
from hashlib import sha256
from time import perf_counter
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from datasets.artifacts import DatasetError, parquet_bytes, read_parquet
from datasets.models import DatasetVersion
from monitoring.events import emit, request_event

from .models import PreprocessingJob, ProcessedArtifact
from .pipeline import FEATURE_SCHEMA, transform


@transaction.atomic
def enqueue(request, version, config):
    version = DatasetVersion.objects.select_for_update().get(pk=version.pk)
    job = version.jobs.filter(status__in=("queued", "running")).first()
    if job is None:
        requester = request.user if request is not None else version.dataset.owner
        job = PreprocessingJob.objects.create(version=version, requester=requester, config=config)
        version.preprocessing_status = job.status
        version.save(update_fields=["preprocessing_status"])
        if request is None:
            emit(requester.pk, "Dataset registry", "Processing queue", "preprocessing.queued", version=version.version)
        else:
            request_event(request, "preprocessing.queued", device_id=version.dataset.device_id, version=version.version)
    return job


@transaction.atomic
def claim(job_id=None):
    now = timezone.now()
    old = now - timedelta(minutes=20)
    available = PreprocessingJob.objects.select_for_update().filter(
        Q(status="queued") | Q(status="running", started_at__lt=old)
    )
    if job_id is not None:
        available = available.filter(pk=job_id)
    job = available.order_by("created_at").first()
    if job is None:
        return None
    job.status, job.started_at, job.lease = "running", now, uuid4()
    job.save(update_fields=["status", "started_at", "lease"])
    DatasetVersion.objects.filter(pk=job.version_id).update(preprocessing_status="running")
    return job


def run_one(job_id=None):
    job = claim(job_id)
    if job is None:
        return False
    started = perf_counter()
    version = job.version
    dataset = version.dataset
    try:
        frame = read_parquet(version.artifact.parquet_bytes)
        output, fit, report, descriptions = transform(frame, job.config)
        data = parquet_bytes(output)
    except (DatasetError, KeyError, ValueError, TypeError, OverflowError) as exc:
        status = "failed"
        error = str(exc)[:160] if isinstance(exc, DatasetError) else "The source columns did not match the preprocessing configuration."
    else:
        status = "succeeded"
        error = ""
    with transaction.atomic():
        if not PreprocessingJob.objects.select_for_update().filter(pk=job.pk, lease=job.lease, status="running").exists():
            return True
        duration_ms = (perf_counter() - started) * 1000
        job.status, job.error, job.finished_at = status, error, timezone.now()
        if status == "succeeded":
            ProcessedArtifact.objects.create(job=job, parquet_bytes=data, checksum=sha256(data).hexdigest())
            job.fitted_config, job.report, job.feature_descriptions = fit, report, descriptions
            job.feature_schema_version = FEATURE_SCHEMA
            emit(job.requester_id or dataset.owner_id, "Preprocessor", "Feature registry", "features.generated",
                 device_id=dataset.device_id, correlation_id=job.pk, rows=len(output), features=len(descriptions))
        job.save()
        version.preprocessing_status = status
        version.save(update_fields=["preprocessing_status"])
        emit(job.requester_id or dataset.owner_id, "Raw dataset", "Preprocessing", "preprocessing.completed",
             device_id=dataset.device_id, correlation_id=job.pk, status=status, duration_ms=duration_ms,
             error_code="processing_failed" if error else "")
    return True
