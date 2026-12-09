import csv
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.handlers.asgi import ASGIRequest
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from accounts.models import User
from accounts.permissions import role_required
from collector.schema import METRICS

from .history import GROUPS, MAX_EXPORT, RANGES, label, requested_range, series
from .models import PipelineEvent
from .services import owned_devices, snapshot

SUMMARY = (
    "cpu_pct", "ram_pct", "gpu_pct", "gpu_vram_used_bytes", "cpu_temp_c", "gpu_temp_c", "disk_read_bps",
    "disk_write_bps", "net_recv_bps", "net_sent_bps", "collector_cpu_ms", "collector_rss_bytes", "sampling_ms",
)


def monitoring_context(request, section="monitoring", *, history=True):
    devices = owned_devices(request.user)
    chosen = request.GET.get("device")
    try:
        device = get_object_or_404(devices, pk=chosen) if chosen else devices.first()
    except ValidationError as exc:
        raise Http404 from exc
    choices = GROUPS[section]
    selection = request.GET.get("metric")
    metric = selection if selection in choices else choices[0]
    range_name = requested_range(request)
    metrics = choices if section != "monitoring" else SUMMARY
    data = snapshot(device) if device else None
    return {
        "owned_devices": devices, "selected_device": device, "snapshot": data,
        "metric_rows": [(key, label(key), METRICS[key], data["metrics"].get(key) if data else None) for key in metrics],
        "metric_options": [(key, label(key)) for key in choices],
        "selected_metric": metric, "ranges": RANGES, "selected_range": range_name,
        "chart": series(device, range_name, metric) if device and history else None,
        "show_processes": section in {"processes", "monitoring"},
    }


@role_required(User.Role.USER)
@never_cache
def analytics(request, section):
    from dashboard.navigation import USER_SECTIONS

    title = next(name for _, items in USER_SECTIONS for slug, name, _ in items if slug == section)
    return render(request, "monitoring/analytics.html", {"title": title, **monitoring_context(request, section)})


class CsvSink:
    def write(self, value):
        return value


@role_required(User.Role.USER)
@never_cache
def export_telemetry(request, pk):
    device = get_object_or_404(owned_devices(request.user), pk=pk)
    start = timezone.now() - timedelta(seconds=RANGES[requested_range(request)])
    records = device.readings.filter(observed_at__gte=start).order_by("-observed_at", "-pk")[:MAX_EXPORT]

    writer = csv.writer(CsvSink())
    header = writer.writerow(["device_id", "observed_at", "stream_id", "sequence", "schema_version", *METRICS])

    def format_row(row):
        return writer.writerow([device.pk, row.observed_at.isoformat(), row.stream_id, row.sequence, row.schema_version,
                                *(row.metrics.get(field, "") for field in METRICS)])

    def export():
        yield header
        for row in records.iterator(chunk_size=500):
            yield format_row(row)

    async def async_export():
        yield header
        async for row in records.aiterator(chunk_size=500):
            yield format_row(row)

    content = async_export() if isinstance(request, ASGIRequest) else export()
    response = StreamingHttpResponse(content, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="telemetry-{device.pk}.csv"'
    response["X-Export-Max-Rows"] = str(MAX_EXPORT)
    return response


def pipeline_events(user):
    return PipelineEvent.objects.filter(owner=user).values(
        "id", "correlation_id", "device_id", "source", "destination", "timestamp", "stage", "status", "duration_ms", "preview",
    )[:60]
