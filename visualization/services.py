from datetime import datetime
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from audit.models import AuditLog
from monitoring.models import PipelineEvent
from monitoring.services import owned_devices

REQUEST_EVENTS = ("authentication.succeeded", "dashboard.opened")

PIPELINE_NODES = (
    {"id": "user", "label": "User", "tier": 0, "icon": "user-round", "description": "Device owner or administrator initiating monitoring, training, or action approvals."},
    {"id": "browser", "label": "Browser", "tier": 0, "icon": "monitor", "description": "Interactive web client rendering dashboards, telemetry charts, and 3D/2D pipeline views."},
    {"id": "laptop", "label": "Laptop", "tier": 0, "icon": "laptop", "description": "Enrolled local workstation or personal computer generating hardware telemetry."},
    {"id": "remote_server", "label": "Remote Server", "tier": 0, "icon": "server", "description": "Optional remote host enrolled for authenticated telemetry collection."},
    {"id": "collector", "label": "Monitoring Collector", "tier": 0, "icon": "radio", "description": "Standalone lightweight psutil/hardware sampler with local buffering and grant verification."},
    {"id": "network", "label": "Network", "tier": 1, "icon": "network", "description": "Authenticated HTTPS/HTTP and WebSocket transport carrying validated telemetry batches."},
    {"id": "django", "label": "Django Backend", "tier": 1, "icon": "server", "description": "API gateway, request validation, rate limiting, and worker orchestration."},
    {"id": "auth", "label": "Authentication", "tier": 1, "icon": "lock-keyhole", "description": "Session authentication, device credential verification, and role/ownership checks."},
    {"id": "database", "label": "Database", "tier": 1, "icon": "database", "description": "Persistent storage for telemetry, versioned datasets, model metadata, incidents, and audit trails."},
    {"id": "preprocessing", "label": "Data Preprocessing", "tier": 1, "icon": "filter", "description": "Causal timestamp alignment, missing-value handling, duplicate removal, and training-only scaling."},
    {"id": "features", "label": "Feature Engineering", "tier": 2, "icon": "layers", "description": "Trailing time-series windows, rolling statistics, rates, and recovery signals."},
    {"id": "ml_engine", "label": "ML Engine", "tier": 2, "icon": "chart-no-axes-combined", "description": "Level 1 fast XGBoost, Random Forest, and threshold baseline classifiers with TreeSHAP."},
    {"id": "confidence", "label": "Confidence Evaluation", "tier": 2, "icon": "gauge", "description": "Probability calibration check and decision-boundary margin evaluation."},
    {"id": "dl_network", "label": "Deep Learning NN", "tier": 2, "icon": "brain-circuit", "description": "Level 2 PyTorch LSTM Autoencoder analyzing temporal reconstruction errors when escalated."},
    {"id": "decision_engine", "label": "Adaptive Decision Engine", "tier": 2, "icon": "workflow", "description": "Combines ML, confidence, DL anomaly scores, baselines, and safety floors into risk states."},
    {"id": "ai_agent", "label": "AI Agent", "tier": 3, "icon": "sparkles", "description": "Level 3 single LangGraph evidence-gathering investigator for escalated incidents."},
    {"id": "tools", "label": "Investigation Tools", "tier": 3, "icon": "search", "description": "18 allowlisted read-only tools inspecting metrics, processes, logs, and correlations."},
    {"id": "approval_center", "label": "Action Approval Center", "tier": 3, "icon": "shield-check", "description": "Human-in-the-loop review gate displaying evidence, impact, and risk before execution."},
    {"id": "action_executor", "label": "Action Executor", "tier": 3, "icon": "list-checks", "description": "Restricted allowlisted executor applying approved actions and verifying recovery."},
    {"id": "dashboard", "label": "Final Dashboard", "tier": 3, "icon": "layout-dashboard", "description": "Role-scoped User and Admin workspaces displaying real-time intelligence and reports."},
)

NODE_IDS = {node["id"] for node in PIPELINE_NODES}

STAGE_ROUTES = {
    "authentication.succeeded": ("browser", "auth", "auth"),
    "dashboard.opened": ("auth", "dashboard", "auth"),
    "collector.authenticated": ("collector", "auth", "monitoring"),
    "metrics.collected": ("laptop", "collector", "monitoring"),
    "telemetry.transmitted": ("collector", "network", "monitoring"),
    "telemetry.received": ("network", "django", "monitoring"),
    "telemetry.rejected": ("network", "django", "monitoring"),
    "telemetry.stored": ("django", "database", "monitoring"),
    "device.disconnected": ("laptop", "collector", "monitoring"),
    "device.registered": ("browser", "database", "monitoring"),
    "dataset.imported": ("browser", "database", "data"),
    "dataset.deleted": ("browser", "database", "data"),
    "preprocessing.queued": ("database", "preprocessing", "data"),
    "preprocessing.started": ("database", "preprocessing", "data"),
    "preprocessing.finished": ("preprocessing", "features", "data"),
    "training.queued": ("features", "ml_engine", "ml"),
    "training.started": ("features", "ml_engine", "ml"),
    "training.progress": ("features", "ml_engine", "ml"),
    "training.finished": ("ml_engine", "database", "ml"),
    "model.evaluated": ("ml_engine", "database", "ml"),
    "model.approved": ("user", "database", "ml"),
    "model.deployed": ("database", "decision_engine", "ml"),
    "inference.configured": ("browser", "decision_engine", "decision"),
    "prediction.outcome_reviewed": ("user", "database", "decision"),
    "ml.predicted": ("features", "ml_engine", "ml"),
    "confidence.evaluated": ("ml_engine", "confidence", "ml"),
    "dl.activated": ("confidence", "dl_network", "dl"),
    "dl.inferred": ("dl_network", "decision_engine", "dl"),
    "temporal.anomaly": ("dl_network", "decision_engine", "dl"),
    "dl.skipped": ("confidence", "decision_engine", "dl"),
    "adaptive.decided": ("decision_engine", "dashboard", "decision"),
    "agent.queued": ("decision_engine", "ai_agent", "agent"),
    "agent.activated": ("decision_engine", "ai_agent", "agent"),
    "agent.tool_called": ("ai_agent", "tools", "agent"),
    "agent.tool_result": ("tools", "ai_agent", "agent"),
    "agent.finished": ("ai_agent", "dashboard", "agent"),
    "agent.preferences_saved": ("browser", "ai_agent", "agent"),
    "incident.reviewed": ("user", "database", "agent"),
    "action.proposed": ("ai_agent", "approval_center", "action"),
    "action.approved": ("user", "approval_center", "action"),
    "action.rejected": ("user", "approval_center", "action"),
    "action.dispatched": ("approval_center", "action_executor", "action"),
    "action.executed": ("approval_center", "action_executor", "action"),
    "recovery.verified": ("action_executor", "dashboard", "action"),
}


def account_activity(user_id):
    return AuditLog.objects.filter(actor_id=user_id, event__in=REQUEST_EVENTS)[:20]


def status_role(stage, status):
    normalized = (status or "").lower()
    if normalized in {"skipped", "not_required"} or stage == "dl.skipped":
        return "skipped"
    if normalized in {"error", "failed", "rejected", "expired", "denied"} or stage == "telemetry.rejected":
        return "error"
    if normalized in {"warning", "offline", "inconclusive", "critical", "high risk", "suspicious", "observed"} or stage in {
        "device.disconnected", "temporal.anomaly",
    }:
        return "warning"
    if stage.startswith("dl.") or stage == "temporal.anomaly":
        return "dl"
    if stage.startswith("agent."):
        return "agent"
    if normalized in {"queued", "running", "processing", "started", "dispatched", "proposed", "investigation required"} or stage in {
        "training.queued", "training.started", "training.progress", "preprocessing.queued",
        "preprocessing.started", "agent.queued", "agent.activated", "agent.tool_called",
        "dl.activated", "action.proposed", "action.dispatched",
    }:
        return "processing"
    return "completed"


def _resolve_route(ev):
    src, dst, category = STAGE_ROUTES.get(ev.stage, ("django", "dashboard", "system"))
    if ev.stage in {"training.queued", "training.started", "training.progress", "training.finished", "model.evaluated"}:
        if "lstm" in (ev.model_version or "").lower() or "lstm" in (ev.source or "").lower():
            if src == "ml_engine":
                src = "dl_network"
            if dst == "ml_engine":
                dst = "dl_network"
            category = "dl"
    return src, dst, category


def serialize_event(ev):
    src_node, dst_node, category = _resolve_route(ev)
    preview = dict(ev.preview or {})
    error_detail = preview.get("error") or preview.get("error_code") or ""
    if not error_detail and (ev.status or "").lower() in {"error", "failed", "rejected", "expired"}:
        error_detail = f"Stage {ev.stage} reported status {ev.status}."
    return {
        "id": str(ev.id),
        "correlation_id": str(ev.correlation_id),
        "parent_event_id": str(ev.parent_event_id) if ev.parent_event_id else None,
        "device_id": str(ev.device_id) if ev.device_id else None,
        "source": ev.source,
        "destination": ev.destination,
        "source_node": src_node,
        "dest_node": dst_node,
        "stage": ev.stage,
        "event_type": ev.stage,
        "category": category,
        "timestamp": ev.timestamp.isoformat(),
        "status": ev.status,
        "status_role": status_role(ev.stage, ev.status),
        "duration_ms": round(float(ev.duration_ms or 0), 2),
        "model_version": ev.model_version or "",
        "preview": preview,
        "error": error_detail,
    }


def _validated_uuid(raw, label):
    if not raw:
        return None
    try:
        return UUID(str(raw))
    except (ValueError, TypeError) as exc:
        raise ValidationError(f"Invalid {label}.") from exc


def _scoped_queryset(user, *, device_id=None, correlation_id=None, after=None):
    if device_id:
        parsed_device = _validated_uuid(device_id, "device identifier")
        if user.is_platform_admin:
            raise PermissionDenied("Administrators cannot inspect private device telemetry events.")
        if not owned_devices(user).filter(pk=parsed_device).exists():
            raise Http404("Device not found in this workspace.")
    else:
        parsed_device = None

    qs = PipelineEvent.objects.filter(owner=user)
    if parsed_device is not None:
        qs = qs.filter(device_id=parsed_device)
    if correlation_id:
        parsed_corr = _validated_uuid(correlation_id, "correlation identifier")
        qs = qs.filter(correlation_id=parsed_corr)
    if after:
        if isinstance(after, str):
            parsed_after = datetime.fromisoformat(after.replace("Z", "+00:00"))
        else:
            parsed_after = after
        if timezone.is_naive(parsed_after):
            parsed_after = timezone.make_aware(parsed_after, timezone.utc)
        qs = qs.filter(timestamp__gt=parsed_after)
    return qs


def scoped_pipeline_events(user, *, device_id=None, correlation_id=None, after=None, limit=80):
    qs = _scoped_queryset(user, device_id=device_id, correlation_id=correlation_id, after=after)
    limit = max(1, min(int(limit), 200))
    if correlation_id:
        rows = list(qs.order_by("timestamp", "pk")[:limit])
    else:
        rows = list(qs.order_by("-timestamp", "-pk")[:limit])[::-1]
    return [serialize_event(ev) for ev in rows]


def correlation_summaries(user, *, device_id=None, limit=25):
    qs = _scoped_queryset(user, device_id=device_id)
    recent = list(qs.order_by("-timestamp", "-pk")[:250])
    grouped = {}
    for ev in recent:
        key = str(ev.correlation_id)
        entry = grouped.get(key)
        if entry is None:
            entry = {
                "correlation_id": key,
                "device_id": str(ev.device_id) if ev.device_id else None,
                "started_at": ev.timestamp.isoformat(),
                "ended_at": ev.timestamp.isoformat(),
                "count": 0,
                "stages": [],
                "status_role": "completed",
                "label": ev.stage,
            }
            grouped[key] = entry
        entry["count"] += 1
        entry["started_at"] = min(entry["started_at"], ev.timestamp.isoformat())
        entry["ended_at"] = max(entry["ended_at"], ev.timestamp.isoformat())
        if ev.stage not in entry["stages"]:
            entry["stages"].append(ev.stage)
        role = status_role(ev.stage, ev.status)
        if role == "error":
            entry["status_role"] = "error"
        elif role == "warning" and entry["status_role"] != "error":
            entry["status_role"] = "warning"
        elif role in {"dl", "agent"} and entry["status_role"] == "completed":
            entry["status_role"] = role
    for entry in grouped.values():
        entry["stages"] = entry["stages"][::-1]
        entry["label"] = f"{entry['stages'][0]} → {entry['stages'][-1]}" if len(entry["stages"]) > 1 else entry["stages"][0]
    summaries = sorted(grouped.values(), key=lambda item: item["ended_at"], reverse=True)
    return summaries[:max(1, min(int(limit), 50))]


def sanitized_report(user, *, device_id=None, correlation_id=None):
    events = scoped_pipeline_events(user, device_id=device_id, correlation_id=correlation_id, limit=200)
    by_stage = {}
    by_status = {}
    for item in events:
        by_stage[item["stage"]] = by_stage.get(item["stage"], 0) + 1
        by_status[item["status_role"]] = by_status.get(item["status_role"], 0) + 1
    return {
        "schema_version": 1,
        "generated_at": timezone.now().isoformat(),
        "scope": user.role,
        "device_id": str(device_id) if device_id else None,
        "correlation_id": str(correlation_id) if correlation_id else None,
        "event_count": len(events),
        "stage_counts": by_stage,
        "status_counts": by_status,
        "events": events,
    }


def admin_operational_events(*, stage="", status="", limit=200):
    qs = PipelineEvent.objects.filter(
        Q(owner__role="admin") | Q(device_id__isnull=True)
    ).exclude(
        stage__in={"telemetry.received", "telemetry.stored", "metrics.collected", "telemetry.transmitted"}
    )
    if stage:
        qs = qs.filter(stage=stage)
    if status:
        qs = qs.filter(status=status)
    return qs.order_by("-timestamp", "-pk")[:limit]
