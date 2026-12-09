from uuid import UUID

import numpy as np
import pandas as pd

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.cache import add_never_cache_headers
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.models import User
from accounts.permissions import role_required
from monitoring.events import request_event
from preprocessing.forms import ProcessingForm
from preprocessing.services import enqueue

from .artifacts import DatasetError, csv_export, read_parquet, read_upload
from .catalog import SOURCES
from .forms import ImportForm
from .models import Dataset
from .services import allowed_datasets, store_version


def route_for(user):
    return "dashboard:public_datasets" if user.is_platform_admin else "dashboard:personal_datasets"


@login_required
@never_cache
def index(request):
    query = request.GET.get("q", "").strip()[:120]
    results = allowed_datasets(request.user)
    if query:
        results = results.filter(name__icontains=query)
    return render(request, "datasets/index.html", {
        "title": "Dataset Management" if request.user.is_platform_admin else "Personal Dataset",
        "page_obj": Paginator(results, 16).get_page(request.GET.get("page")), "q": query,
        "sources": SOURCES if request.user.is_platform_admin else (),
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def upload(request, pk=None):
    dataset = get_object_or_404(allowed_datasets(request.user), pk=pk) if pk else None
    public = request.user.is_platform_admin
    form = ImportForm(
        request.POST if request.method == "POST" else None, request.FILES or None,
        public=public, adding=dataset is None,
    )
    if request.method == "POST" and form.is_valid():
        fields = form.cleaned_data
        try:
            original, kind, frame = read_upload(fields["file"])
            with transaction.atomic():
                if dataset is None:
                    dataset = Dataset.objects.create(
                        owner=request.user, name=fields["name"],
                        scope=Dataset.Scope.PUBLIC if public else Dataset.Scope.PERSONAL,
                    )
                version = store_version(
                    request, dataset, frame, original=original, format_name=kind,
                    source_url=fields["source_url"], license_name=fields["source_license"], label=fields["label_column"],
                    provenance={"notes": fields["provenance"], "filename": fields["file"].name},
                )
        except DatasetError as exc:
            form.add_error("file", str(exc))
        else:
            messages.success(request, f"Dataset version {version.version} imported.")
            return redirect("dashboard:dataset_version", pk=dataset.pk, version=version.version)
    return render(request, "datasets/upload.html", {
        "title": "Import dataset version" if pk else "Import dataset", "form": form, "sources": SOURCES if public else (),
    })


def _select(request, pk, version):
    dataset = get_object_or_404(allowed_datasets(request.user), pk=pk)
    selected = get_object_or_404(dataset.versions, version=version) if version else dataset.versions.first()
    if selected is None:
        raise Http404
    return dataset, selected


def _data(version, job_id):
    if not job_id:
        return bytes(version.artifact.parquet_bytes), None
    job = get_object_or_404(version.jobs, pk=UUID(job_id), status="succeeded")
    return bytes(job.artifact.parquet_bytes), job


def _chart(frame, column, time_column, kind):
    if column not in frame:
        return None
    values = pd.to_numeric(frame[column], errors="coerce").replace([np.inf, -np.inf], np.nan)
    if kind == "time" and time_column in frame:
        if pd.api.types.is_numeric_dtype(frame[time_column]):
            times = frame[time_column]
            axis = "value"
        else:
            times = pd.to_datetime(frame[time_column], format="mixed", errors="coerce", utc=True)
            axis = "time"
        valid = times.notna() & values.notna()
        if valid.any():
            points = pd.DataFrame({"time": times[valid], "value": values[valid]}).sort_values("time")
            step = max(1, (len(points) + 599) // 600)
            if axis == "time":
                return {"kind": "time", "axis": axis, "name": column,
                        "points": [[time.isoformat(), float(value)] for time, value in points.iloc[::step].itertuples(index=False)]}
            return {"kind": "time", "axis": axis, "name": column,
                    "points": [[float(time), float(value)] for time, value in points.iloc[::step].itertuples(index=False)]}
    present = values.dropna()
    if present.empty:
        return None
    counts, edges = np.histogram(present, bins=min(16, max(1, present.nunique())))
    return {"kind": "distribution", "name": column,
            "labels": [f"{left:.4g}–{right:.4g}" for left, right in zip(edges[:-1], edges[1:])],
            "counts": counts.tolist()}


@login_required
@never_cache
def detail(request, pk, version=None):
    dataset, selected = _select(request, pk, version)
    job_id = request.GET.get("job")
    try:
        raw, job = _data(selected, job_id)
    except (ValueError, TypeError) as exc:
        raise Http404 from exc
    frame = read_parquet(raw)
    columns = list(frame.columns)
    query = request.GET.get("q", "").strip()[:120]
    column = request.GET.get("column", "")
    time_column = request.GET.get("time_column", "observed_at")
    filter_column = request.GET.get("filter_column", "")
    if query and filter_column in frame:
        frame = frame[frame[filter_column].astype("string").str.contains(query, regex=False, case=False, na=False)]
    elif query:
        matches = pd.Series(False, index=frame.index)
        for name in columns:
            matches |= frame[name].astype("string").str.contains(query, regex=False, case=False, na=False)
        frame = frame[matches]
    page = Paginator(range(len(frame)), 20).get_page(request.GET.get("page"))
    preview = frame.iloc[page.start_index() - 1:page.end_index()] if len(frame) else frame
    rows = preview.astype("string").fillna("—").values.tolist()
    chart = _chart(frame, column, time_column, request.GET.get("chart"))
    pipeline_summary = {
        "raw_rows": selected.record_count,
        "quality": selected.quality,
        "job_id": str(job.pk) if job else None,
        "job_report": job.report if job else None,
        "fitted_config": job.fitted_config if job else None,
        "feature_count": len(job.feature_descriptions) if job else 0,
        "trace_url": f"/dashboard/data/{dataset.pk}/v/{selected.version}/trace/" if job else None,
    }
    return render(request, "datasets/detail.html", {
        "title": dataset.name, "dataset": dataset, "version": selected, "job": job,
        "columns": columns, "rows": rows, "page_obj": page, "q": query,
        "column": column, "time_column": time_column, "filter_column": filter_column,
        "chart": chart, "jobs": selected.jobs.all()[:15], "form": ProcessingForm(version=selected),
        "pipeline_summary": pipeline_summary,
    })


def _json_cell(value):
    if value is None or (isinstance(value, float) and not np.isfinite(value)) or pd.isna(value):
        return None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return round(float(value), 4)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    return str(value)[:140]


@login_required
@never_cache
@require_GET
def trace_record(request, pk, version):
    _, selected = _select(request, pk, version)
    job_id = request.GET.get("job", "")
    raw_idx = request.GET.get("row", "0")
    if not raw_idx.isdigit():
        return JsonResponse({"detail": "Enter a valid non-negative row index."}, status=400)
    try:
        processed_bytes, job = _data(selected, job_id)
    except (ValueError, TypeError):
        return JsonResponse({"detail": "Select a completed preprocessing run."}, status=400)
    if job is None:
        return JsonResponse({"detail": "Select a completed preprocessing run."}, status=400)
    raw_frame = read_parquet(bytes(selected.artifact.parquet_bytes))
    proc_frame = read_parquet(processed_bytes)
    idx = int(raw_idx)
    if idx < 0 or idx >= len(raw_frame):
        return JsonResponse({"detail": f"Row index must be between 0 and {max(0, len(raw_frame) - 1)}."}, status=400)
    raw_row = {col: _json_cell(raw_frame.iloc[idx][col]) for col in list(raw_frame.columns)[:30]}
    proc_idx = min(idx, len(proc_frame) - 1) if len(proc_frame) else None
    proc_row = {}
    generated_row = {}
    if proc_idx is not None:
        for col in proc_frame.columns:
            val = _json_cell(proc_frame.iloc[proc_idx][col])
            if col.startswith("fl_"):
                generated_row[col] = val
            elif len(proc_row) < 30:
                proc_row[col] = val
    response = JsonResponse({
        "row_index": idx,
        "processed_index": proc_idx,
        "raw_rows": len(raw_frame),
        "processed_rows": len(proc_frame),
        "raw": raw_row,
        "processed": proc_row,
        "generated_features": generated_row,
    })
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_POST
def process(request, pk, version):
    dataset, selected = _select(request, pk, version)
    form = ProcessingForm(request.POST, version=selected)
    if not form.is_valid():
        for error in form.errors.values():
            messages.error(request, str(error[0]))
    else:
        enqueue(request, selected, form.cleaned_data)
        messages.success(request, "Preprocessing queued. Check the version page for results.")
    return redirect("dashboard:dataset_version", pk=dataset.pk, version=version)


@login_required
@never_cache
def download(request, pk, version, format_name):
    _, selected = _select(request, pk, version)
    try:
        raw, job = _data(selected, request.GET.get("job"))
    except (ValueError, TypeError) as exc:
        raise Http404 from exc
    if format_name == "csv":
        payload, content_type = csv_export(read_parquet(raw)), "text/csv; charset=utf-8"
    elif format_name == "parquet":
        payload, content_type = raw, "application/vnd.apache.parquet"
    else:
        raise Http404
    kind = "processed" if job else "raw"
    response = HttpResponse(payload, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="failurelens-v{version}-{kind}.{format_name}"'
    add_never_cache_headers(response)
    return response


@login_required
@require_POST
def delete(request, pk):
    dataset = get_object_or_404(allowed_datasets(request.user), pk=pk)
    with transaction.atomic():
        request_event(request, "dataset.deleted", device_id=dataset.device_id)
        dataset.delete()
    messages.success(request, "Dataset and its versions removed.")
    return redirect(route_for(request.user))



public_index = role_required(User.Role.ADMIN)(index)
personal_index = role_required(User.Role.USER)(index)
