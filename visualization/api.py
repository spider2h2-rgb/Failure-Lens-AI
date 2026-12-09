import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from audit.models import AuditLog

from .services import account_activity, correlation_summaries, sanitized_report, scoped_pipeline_events


class ActivityEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = ("request_id", "event", "status", "created_at", "duration_ms", "target")


@api_view(["GET"])
def activity_feed(request):
    response = Response({"events": ActivityEventSerializer(account_activity(request.user.pk), many=True).data})
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["GET"])
def pipeline_events_api(request):
    device_id = request.GET.get("device") or None
    correlation_id = request.GET.get("correlation_id") or None
    after = request.GET.get("after") or None
    raw_limit = request.GET.get("limit", "80")
    limit = int(raw_limit) if raw_limit.isdigit() else 80
    try:
        events = scoped_pipeline_events(
            request.user, device_id=device_id, correlation_id=correlation_id, after=after, limit=limit,
        )
        correlations = correlation_summaries(request.user, device_id=device_id)
    except PermissionDenied:
        return Response({"detail": "Forbidden."}, status=403)
    except Http404:
        return Response({"detail": "Device not found."}, status=404)
    except (ValidationError, ValueError):
        return Response({"detail": "Invalid query filter."}, status=400)
    response = Response({"events": events, "correlations": correlations})
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["GET"])
def pipeline_export_api(request):
    device_id = request.GET.get("device") or None
    correlation_id = request.GET.get("correlation_id") or None
    try:
        report = sanitized_report(request.user, device_id=device_id, correlation_id=correlation_id)
    except PermissionDenied:
        return Response({"detail": "Forbidden."}, status=403)
    except Http404:
        return Response({"detail": "Device not found."}, status=404)
    except (ValidationError, ValueError):
        return Response({"detail": "Invalid query filter."}, status=400)
    payload = json.dumps(report, indent=2)
    response = HttpResponse(payload, content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="failurelens-pipeline-report.json"'
    response["Cache-Control"] = "private, no-store"
    return response
