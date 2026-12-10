from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.forms import AccessForm
from accounts.models import User
from accounts.permissions import role_required
from accounts.services import update_account_access
from actions.models import ActionProposal
from audit.models import AuditLog
from audit.services import record_event
from collector.schema import METRICS
from core.models import ContactMessage
from datasets.models import Dataset
from decision_engine.models import DeviceIntelligence, Prediction
from decision_engine.quality import monitored_quality
from devices.models import DeviceRegistration
from incidents.models import Incident
from ml_engine.models import ModelVersion
from monitoring.history import label as metric_label, series
from monitoring.models import PipelineEvent, TelemetryReading
from monitoring.services import owned_devices, snapshot
from monitoring.views import monitoring_context
from notifications.models import Notification
from visualization.services import admin_operational_events

from .navigation import ADMIN_SECTIONS, SECTION_NOTES, USER_SECTIONS, dashboard_route


def _overview_trend(device, metric):
    for range_name, buckets in (("15m", 300), ("1h", 240)):
        data = series(device, range_name, metric, bucket_count=buckets)
        if sum(1 for _, val in data["points"] if val is not None) >= 2:
            return data
    return None


def _metric_items(keys, metrics_map, short_labels=None):
    short_labels = short_labels or {}
    return [
        {
            "key": key,
            "label": short_labels.get(key, metric_label(key)),
            "unit": METRICS[key],
            "value": metrics_map.get(key),
        }
        for key in keys
    ]


@login_required
def home(request):
    return redirect(dashboard_route(request.user))


def platform_stats():
    return {
        "accounts": User.objects.count(),
        "active_accounts": User.objects.filter(is_active=True).count(),
        "admins": User.objects.filter(is_active=True, role=User.Role.ADMIN).count(),
        "devices": DeviceRegistration.objects.count(),
        "messages": ContactMessage.objects.count(),
        "datasets": Dataset.objects.count(),
        "models": ModelVersion.objects.count(),
        "predictions": Prediction.objects.count(),
        "incidents": Incident.objects.count(),
        "pipeline_events": PipelineEvent.objects.count(),
    }


@role_required(User.Role.ADMIN)
@never_cache
def admin_home(request):
    response = render(request, "dashboard/admin.html", {"stats": platform_stats(), "title": "Overview"})
    record_event(request, "dashboard.opened", target=User.Role.ADMIN)
    return response


@role_required(User.Role.USER)
@never_cache
def user_home(request):
    context = monitoring_context(request, history=False)
    selected = context["selected_device"]
    snap = context["snapshot"]
    metrics_map = snap["metrics"] if snap else {}
    has_sample = bool(snap and snap.get("observed_at"))
    is_stale = bool(has_sample and snap.get("stale"))
    device_query = f"?device={selected.pk}" if selected else ""
    primary_specs = (
        ("cpu_pct", "CPU", "trend-cpu", f"/dashboard/user/cpu/{device_query}"),
        ("ram_pct", "RAM", "trend-ram", f"/dashboard/user/memory/{device_query}"),
        ("cpu_temp_c", "CPU temperature", "trend-temp", f"/dashboard/user/system-health/{device_query}"),
    )
    primary_vitals = []
    for key, short_label, script_id, href in primary_specs:
        value = metrics_map.get(key)
        trend = (
            _overview_trend(selected, key)
            if selected and has_sample and not is_stale and value is not None
            else None
        )
        primary_vitals.append({
            "key": key,
            "label": short_label,
            "unit": METRICS[key],
            "value": value,
            "script_id": script_id,
            "href": href,
            "trend": trend,
        })
    gpu_metrics = _metric_items(
        ("gpu_pct", "gpu_vram_used_bytes", "gpu_temp_c"),
        metrics_map,
        {"gpu_pct": "Utilization", "gpu_vram_used_bytes": "VRAM used", "gpu_temp_c": "GPU temperature"},
    )
    io_metrics = _metric_items(
        ("disk_read_bps", "disk_write_bps", "net_recv_bps", "net_sent_bps"),
        metrics_map,
        {"disk_read_bps": "Disk read", "disk_write_bps": "Disk write", "net_recv_bps": "Network recv", "net_sent_bps": "Network send"},
    )
    collector_metrics = _metric_items(
        ("collector_cpu_ms", "collector_rss_bytes", "sampling_ms"),
        metrics_map,
        {"collector_cpu_ms": "Collector CPU", "collector_rss_bytes": "Collector RAM", "sampling_ms": "Sample time"},
    )
    response = render(request, "dashboard/user.html", {
        "title": "Overview", "devices": request.user.devices.count(),
        "notifications": Notification.objects.filter(recipient=request.user, read_at__isnull=True).count(),
        "latest_prediction": selected.predictions.first() if selected else None,
        "device_intelligence": getattr(selected, "intelligence", None) if selected else None,
        "has_sample": has_sample,
        "is_stale": is_stale,
        "primary_vitals": primary_vitals,
        "gpu_metrics": gpu_metrics,
        "io_metrics": io_metrics,
        "collector_metrics": collector_metrics,
        **context,
    })
    record_event(request, "dashboard.opened", target=User.Role.USER)
    return response


@role_required(User.Role.ADMIN)
@never_cache
def users(request):
    query = request.GET.get("q", "").strip()[:150]
    role = request.GET.get("role", "")
    status = request.GET.get("status", "")
    accounts = User.objects.order_by("username", "pk")
    if query:
        accounts = accounts.filter(
            Q(username__icontains=query) | Q(email__icontains=query)
            | Q(first_name__icontains=query) | Q(last_name__icontains=query)
        )
    if role in User.Role.values:
        accounts = accounts.filter(role=role)
    if status in ("active", "inactive"):
        accounts = accounts.filter(is_active=status == "active")
    return render(request, "dashboard/users.html", {
        "title": "User Management", "page_obj": Paginator(accounts, 12).get_page(request.GET.get("page")),
        "q": query, "role_filter": role, "status_filter": status,
    })


@role_required(User.Role.ADMIN)
@require_POST
def account_access(request, user_id):
    get_object_or_404(User, pk=user_id)
    form = AccessForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a valid role and account status.")
    else:
        try:
            update_account_access(request, user_id, **form.cleaned_data)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            messages.success(request, "Account access saved.")
    return redirect("dashboard:users")


@role_required(User.Role.ADMIN)
@never_cache
def contact_messages(request):
    page = Paginator(ContactMessage.objects.all(), 15).get_page(request.GET.get("page"))
    return render(request, "dashboard/contact_messages.html", {"title": "Contact Messages", "page_obj": page})


@role_required(User.Role.ADMIN)
@never_cache
def audit(request):
    entries = AuditLog.objects.filter(
        Q(event__startswith="authentication.")
        | Q(event__in=("account.registered", "account.access_updated", "authorization.denied"))
    ).select_related("actor")
    page = Paginator(entries, 25).get_page(request.GET.get("page"))
    return render(request, "dashboard/audit.html", {"title": "Security and Audit", "page_obj": page})


def section_view(request, section, groups):
    item = next((item for _, group in groups for item in group if item[0] == section), None)
    if item is None:
        raise Http404
    _, title, icon = item
    return render(request, "dashboard/section.html", {
        "title": title, "icon_name": icon,
        "note": SECTION_NOTES.get(section, "This workspace section will become available when its data source is configured."),
    })


@role_required(User.Role.ADMIN)
@never_cache
def admin_section(request, section):
    if section in {"platform-analytics", "devices"}:
        return render(request, "dashboard/platform.html", {
            "stats": platform_stats(), "device_only": section == "devices",
            "title": "Platform Analytics" if section == "platform-analytics" else "Device Management",
        })
    return section_view(request, section, ADMIN_SECTIONS)


@role_required(User.Role.USER)
@never_cache
def user_section(request, section):
    return section_view(request, section, USER_SECTIONS)


@role_required(User.Role.USER)
@never_cache
def user_system_health(request):
    devices = list(owned_devices(request.user).prefetch_related("baselines", "intelligence__ml_model__job", "intelligence__dl_model__job"))
    cards = []
    for device in devices:
        snap = snapshot(device)
        latest_pred = device.predictions.select_related("ml_model__job", "dl_model__job").first()
        intel = getattr(device, "intelligence", None)
        open_incidents = device.incidents.filter(state="open").count()
        cards.append({
            "device": device,
            "snapshot": snap,
            "prediction": latest_pred,
            "intelligence": intel,
            "baselines": device.baselines.count(),
            "open_incidents": open_incidents,
        })
    return render(request, "dashboard/system_health.html", {
        "title": "System Health",
        "cards": cards,
    })


@role_required(User.Role.USER)
@never_cache
def user_performance_reports(request):
    devices = owned_devices(request.user)
    preds = Prediction.objects.filter(device__in=devices)
    state_counts = list(preds.values("state").annotate(total=Count("id")).order_by("-total"))
    latency = preds.aggregate(avg_infer=Avg("duration_ms"), avg_e2e=Avg("end_to_end_ms"))
    incidents = Incident.objects.filter(device__in=devices)
    verified_incidents = incidents.exclude(verified_cause="").filter(investigation__status="completed").select_related("investigation")
    comparable = [(i.verified_cause, i.investigation.report.get("cause")) for i in verified_incidents[:200] if i.investigation.report.get("cause") not in (None, "", "unknown")]
    actions = ActionProposal.objects.filter(device__in=devices)
    action_counts = list(actions.values("status").annotate(total=Count("id")).order_by("status"))
    device_rows = [
        {
            "device": d,
            "readings": d.readings.count(),
            "predictions": d.predictions.count(),
            "incidents": d.incidents.count(),
        }
        for d in devices
    ]
    return render(request, "dashboard/performance_reports.html", {
        "title": "Performance Reports",
        "device_rows": device_rows,
        "quality": monitored_quality(devices),
        "state_counts": state_counts,
        "latency": latency,
        "total_predictions": preds.count(),
        "total_incidents": incidents.count(),
        "verified_incidents": verified_incidents.count(),
        "comparable_causes": len(comparable),
        "matched_causes": sum(a == b for a, b in comparable),
        "action_counts": action_counts,
    })


@role_required(User.Role.ADMIN)
@never_cache
def admin_system_logs(request):
    stage = request.GET.get("stage", "").strip()[:45]
    status = request.GET.get("status", "").strip()[:24]
    qs = admin_operational_events(stage=stage, status=status, limit=300)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    stage_counts = list(
        PipelineEvent.objects.values("stage", "status").annotate(total=Count("id")).order_by("-total")[:20]
    )
    return render(request, "dashboard/system_logs.html", {
        "title": "System Logs",
        "page_obj": page,
        "stage_counts": stage_counts,
        "stage_filter": stage,
        "status_filter": status,
    })


@role_required(User.Role.ADMIN)
@never_cache
def admin_decision_engine(request):
    state_counts = list(Prediction.objects.values("state").annotate(total=Count("id")).order_by("-total"))
    dl_status_counts = list(Prediction.objects.values("dl_status").annotate(total=Count("id")).order_by("-total"))
    active_slots = {
        "total_profiles": DeviceIntelligence.objects.count(),
        "ml_deployed": DeviceIntelligence.objects.filter(ml_model__isnull=False).count(),
        "dl_deployed": DeviceIntelligence.objects.filter(dl_model__isnull=False).count(),
        "safety_floor_enabled": DeviceIntelligence.objects.filter(critical_ram_floor_pct__isnull=False).count(),
    }
    policy_states = (
        ("Healthy", "Calibrated ML below threshold with sufficient margin; LSTM skipped unless periodic check is due."),
        ("Observe", "Workload context classifier or standalone LSTM active without corroborated risk."),
        ("Suspicious", "Single signal crossed validation threshold (ML, LSTM reconstruction, or baseline drift)."),
        ("Investigation Required", "Unusual LSTM reconstruction persisted across two or more consecutive cycles."),
        ("High Risk", "Calibrated ML risk and unusual LSTM agree, or calibrated ML exceeds threshold by >= 0.20."),
        ("Critical", "Two consecutive samples breached owner-configured available RAM floor; immediate alert emitted."),
        ("Uncertain", "Classifier lacks calibration support or score margin < 0.15."),
        ("Insufficient Data", "Latest telemetry is stale, device is offline, or compatible model is missing."),
    )
    return render(request, "dashboard/decision_engine.html", {
        "title": "Adaptive Decision Engine",
        "state_counts": state_counts,
        "dl_status_counts": dl_status_counts,
        "active_slots": active_slots,
        "policy_states": policy_states,
    })


@role_required(User.Role.ADMIN)
@never_cache
def admin_performance(request):
    models_qs = ModelVersion.objects.select_related("job", "job__dataset_version__dataset").order_by("-created_at")[:25]
    model_rows = []
    for mv in models_qs:
        ev = mv.evaluation or {}
        lat = ev.get("latency", {})
        res = ev.get("training_resources", {})
        model_rows.append({
            "model": mv,
            "scope": ev.get("source_scope", mv.job.dataset_version.dataset.scope),
            "median_ms": lat.get("median_ms"),
            "p95_ms": lat.get("p95_ms"),
            "p99_ms": lat.get("p99_ms"),
            "cpu_ms": res.get("process_cpu_ms"),
            "end_rss_mib": res.get("end_rss_mib"),
        })
    stage_avgs = list(
        PipelineEvent.objects.values("stage").annotate(avg_ms=Avg("duration_ms"), count=Count("id")).order_by("-count")[:15]
    )
    return render(request, "dashboard/performance_analytics.html", {
        "title": "Performance Analytics",
        "stats": platform_stats(),
        "model_rows": model_rows,
        "stage_avgs": stage_avgs,
    })
