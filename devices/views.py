from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import User
from accounts.permissions import role_required
from audit.services import record_event
from monitoring.events import request_event

from .credentials import issue, secret_for, verifies
from .forms import DeviceForm


@role_required(User.Role.USER)
@never_cache
def list_devices(request):
    page = Paginator(request.user.devices.all(), 15).get_page(request.GET.get("page"))
    return render(request, "devices/list.html", {"title": "My Devices", "page_obj": page})


@role_required(User.Role.USER)
@require_http_methods(["GET", "POST"])
def connect(request):
    form = DeviceForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            device = form.save(commit=False)
            device.owner = request.user
            nonce = issue(device)
            device.save()
            record_event(request, "device.registered", target=device.pk)
            request_event(request, "device.registered", device_id=device.pk)
        request.session["recent_enrollment"] = (str(device.pk), nonce, int(timezone.now().timestamp()))
        messages.success(request, "Device registered.")
        return redirect("dashboard:device", pk=device.pk)
    return render(request, "devices/connect.html", {"title": "Connect Device", "form": form})


@role_required(User.Role.USER)
@never_cache
def detail(request, pk):
    device = get_object_or_404(request.user.devices, pk=pk)
    pending = request.session.get("recent_enrollment")
    credential = None
    if pending and pending[0] == str(pk):
        request.session.pop("recent_enrollment", None)
        if timezone.now().timestamp() - pending[2] <= 300:
            secret = secret_for(pk, pending[1])
            if verifies(device, secret):
                credential = secret
    return render(request, "devices/detail.html", {
        "title": device.label, "device": device, "credential": credential,
        "collector_origin": request.build_absolute_uri("/")[:-1],
    })


@role_required(User.Role.USER)
@require_POST
def manage(request, pk, action):
    with transaction.atomic():
        device = get_object_or_404(request.user.devices.select_for_update(), pk=pk)
        if action == "remove":
            request_event(request, "device.removed", device_id=device.pk)
            device.delete()
            messages.success(request, "Device and its unsaved telemetry removed.")
            return redirect("dashboard:devices")
        if action in {"rotate", "revoke"}:
            device.last_seen_at = None
            device.reported_online = False
            device.credential_revoked_at = timezone.now()
            device.credential_digest = ""
            if action == "rotate":
                nonce = issue(device)
            device.save(update_fields=[
                "credential_digest", "credential_revoked_at", "last_seen_at", "reported_online",
            ])
            request_event(request, f"device.credential_{action}", device_id=device.pk)
            if action == "rotate":
                request.session["recent_enrollment"] = (str(pk), nonce, int(timezone.now().timestamp()))
            messages.success(request, "Enrollment credential rotated." if action == "rotate" else "Enrollment credential revoked.")
        elif action == "interval":
            value = request.POST.get("interval_seconds", "")
            if not value.isascii() or not value.isdigit() or len(value) > 3 or not 2 <= int(value) <= 300:
                messages.error(request, "Enter a sampling interval from 2 to 300 seconds.")
            else:
                device.interval_seconds = int(value)
                device.save(update_fields=["interval_seconds"])
                request_event(request, "device.interval_changed", device_id=device.pk, seconds=device.interval_seconds)
                messages.success(request, "Sampling interval saved.")
        else:
            raise Http404
    return redirect("dashboard:device", pk=pk)


@role_required(User.Role.USER)
def download_collector(request):
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name in ("__init__.py", "__main__.py", "hardware.py", "sampler.py", "schema.py", "transport.py", "approved_actions.py", "requirements.txt"):
            archive.write(settings.BASE_DIR / "collector" / name, f"collector/{name}")
        archive.write(settings.BASE_DIR / "docs" / "collector.md", "COLLECTOR.md")
    output.seek(0)
    response = FileResponse(output, as_attachment=True, filename="failurelens-collector.zip")
    response["Cache-Control"] = "private, no-store"
    return response
