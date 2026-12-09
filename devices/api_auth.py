import re
from ipaddress import ip_address
from urllib.parse import urlsplit

from django.conf import settings
from rest_framework.response import Response

from accounts.services import consume_auth_budget

from .credentials import enabled_enrollments, verifies


def is_loopback(value):
    if value == "localhost":
        return True
    try:
        return ip_address(value).is_loopback
    except ValueError:
        return False


def authorize_collector(request, pk):
    host = urlsplit("//" + request.get_host()).hostname
    if not request.is_secure() and not (
        settings.LOCAL and is_loopback(host) and is_loopback(request.META.get("REMOTE_ADDR"))
    ):
        return None, None, Response({"detail": "Use HTTPS outside loopback development."}, status=403)
    authorization = request.headers.get("Authorization", "")
    device = enabled_enrollments().filter(pk=pk).only(
        "id", "owner_id", "credential_digest", "credential_revoked_at"
    ).first()
    secret = authorization[7:]
    if not re.fullmatch(r"Bearer [a-f0-9]{64}", authorization) or not verifies(device, secret):
        if not consume_auth_budget(request, "", purpose="collector"):
            return None, None, Response({"detail": "Retry later."}, status=429, headers={"Retry-After": "60"})
        return None, None, Response({"detail": "Device enrollment credentials were rejected."}, status=401)
    if request.content_type != "application/json":
        return None, None, Response({"detail": "Use application/json."}, status=415)
    return device, secret, None
