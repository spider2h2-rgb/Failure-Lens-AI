from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from accounts.services import consume_auth_budget
from devices.api_auth import authorize_collector

from .events import emit
from .services import EnrollmentDenied, RateLimit, ingest, owned_devices, snapshot
from .validation import InvalidSample, read_batch
from .views import pipeline_events


@api_view(["GET"])
def events(request):
    response = Response({"events": list(pipeline_events(request.user))})
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def collect(request, pk):
    device, secret, denied = authorize_collector(request, pk)
    if denied:
        return denied
    try:
        samples = read_batch(request.stream)
        data = ingest(pk, secret, samples, request.request_id, request.started_at)
    except InvalidSample as exc:
        if not consume_auth_budget(request, "", purpose="collector-validation"):
            return Response({"detail": "Retry later."}, status=429, headers={"Retry-After": "60"})
        emit(device.owner_id, "Django API", "Validation", "telemetry.rejected", status="error",
             correlation_id=request.request_id, device_id=pk, error_code="invalid_sample")
        return Response({"detail": str(exc)}, status=422)
    except RateLimit:
        return Response({"detail": "Device throughput limit reached."}, status=429, headers={"Retry-After": "15"})
    except EnrollmentDenied:
        return Response({"detail": "Device enrollment credentials were rejected."}, status=401)
    return Response(data)


@api_view(["GET"])
def device_snapshot(request, pk):
    if request.user.role != "user":
        raise PermissionDenied
    device = get_object_or_404(owned_devices(request.user), pk=pk)
    response = Response(snapshot(device))
    response["Cache-Control"] = "private, no-store"
    return response
