from hashlib import sha256

from django.db import transaction
from django.db.models import Max

from monitoring.events import emit, request_event

from .artifacts import DatasetError, parquet_bytes, quality_report, validate_frame
from .models import Dataset, DatasetVersion, RawArtifact


def allowed_datasets(user):
    if user.is_platform_admin:
        return Dataset.objects.filter(scope=Dataset.Scope.PUBLIC)
    return Dataset.objects.filter(owner=user, scope=Dataset.Scope.PERSONAL)


@transaction.atomic
def store_version(request, dataset, frame, *, original=b"", format_name="parquet",
                  source_url="", license_name="", label="", provenance=None):
    validate_frame(frame)
    if label and (label not in frame.columns or not frame[label].notna().any()):
        raise DatasetError("Select a populated independent label column.")
    raw = parquet_bytes(frame)
    dataset = Dataset.objects.select_for_update().get(pk=dataset.pk)
    sequence = (dataset.versions.aggregate(highest=Max("version"))["highest"] or 0) + 1
    version = DatasetVersion.objects.create(
        dataset=dataset, version=sequence, source_url=source_url, source_license=license_name,
        provenance=provenance or {}, record_count=len(frame), label_column=label,
        schema={column: str(dtype) for column, dtype in frame.dtypes.items()},
        available_features=[column for column in frame.columns if column != label], quality=quality_report(frame),
    )
    RawArtifact.objects.create(
        version=version, original_bytes=original, original_format=format_name, parquet_bytes=raw,
        checksum=sha256(original or raw).hexdigest(),
    )
    if request is None:
        emit(dataset.owner_id, "Verified data source", "Dataset registry", "dataset.imported", rows=len(frame), version=sequence)
    else:
        request_event(request, "dataset.imported", device_id=dataset.device_id, rows=len(frame), version=sequence)
    return version
