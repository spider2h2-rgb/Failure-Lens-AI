import secrets
from hashlib import sha256

from django.conf import settings
from django.utils.crypto import constant_time_compare, salted_hmac


def enabled_enrollments():
    from .models import DeviceRegistration

    enrolled = DeviceRegistration.objects.filter(owner__is_active=True, owner__role="user")
    return enrolled if settings.ENABLE_DEMO_ACCOUNTS else enrolled.filter(owner__is_demo=False)


def secret_for(device_id, nonce):
    return salted_hmac("failurelens.collector.enroll", f"{device_id}:{nonce}", algorithm="sha256").hexdigest()


def digest(secret):
    return sha256(secret.encode("ascii")).hexdigest()


def issue(device):
    nonce = secrets.token_urlsafe(32)
    device.credential_digest = digest(secret_for(device.pk, nonce))
    device.credential_revoked_at = None
    return nonce


def verifies(device, secret):
    return bool(
        device and device.credential_digest and not device.credential_revoked_at
        and constant_time_compare(device.credential_digest, digest(secret))
    )
