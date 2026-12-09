from datetime import timedelta

from django.conf import settings
from django.contrib.auth import login
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac

from audit.services import record_event
from notifications.services import notify

from .models import ActiveSession, LoginAttempt, User

DEMO_ACCOUNTS = {
    User.Role.ADMIN: ("demo_admin", "admin@failurelens.ai", "Admin@12345"),
    User.Role.USER: ("demo_user", "user@failurelens.ai", "User@12345"),
}
SESSION_TRACKER = "failurelens_session"
LOGIN_WINDOW = timedelta(minutes=15)


def consume_auth_budget(request, identifier, purpose="login"):
    now = timezone.now()
    source = request.META.get("REMOTE_ADDR", "unknown")
    scopes = [(source, 30)]
    if identifier:
        scopes.append((f"{source}|{identifier.strip().lower()}", 8))
    with transaction.atomic():
        buckets = []
        for scope, limit in scopes:
            key = salted_hmac(f"failurelens-{purpose}", scope, algorithm="sha256").hexdigest()
            bucket, _ = LoginAttempt.objects.select_for_update().get_or_create(
                key=key, defaults={"window_started_at": now}
            )
            if bucket.window_started_at + LOGIN_WINDOW <= now:
                bucket.window_started_at = now
                bucket.attempts = 0
                bucket.save(update_fields=["window_started_at", "attempts"])
            if bucket.attempts >= limit:
                return False
            buckets.append(bucket)
        LoginAttempt.objects.filter(pk__in=[bucket.pk for bucket in buckets]).update(
            attempts=F("attempts") + 1
        )
    return True


def register_browser_session(request, user):
    active_session = ActiveSession.objects.create(
        user=user,
        browser=request.META.get("HTTP_USER_AGENT", "Unknown browser")[:120],
        expires_at=request.session.get_expiry_date(),
    )
    request.session[SESSION_TRACKER] = str(active_session.pk)


def sign_in(request, user, remember=False):
    login(request, user)
    request.session.set_expiry(60 * 60 * 24 * 14 if remember else 0)
    register_browser_session(request, user)
    record_event(request, "authentication.succeeded", actor=user, target=user.role)


def update_account_access(request, user_id, role, is_active):
    with transaction.atomic():
        active_admins = User.objects.filter(role=User.Role.ADMIN, is_active=True)
        if not settings.ENABLE_DEMO_ACCOUNTS:
            active_admins = active_admins.filter(is_demo=False)
        administrators = list(active_admins.select_for_update().order_by("pk"))
        if all(account.pk != request.user.pk for account in administrators):
            raise PermissionDenied
        target = next((account for account in administrators if account.pk == user_id), None)
        if target is None:
            target = User.objects.select_for_update().get(pk=user_id)
        if target.is_platform_admin and (role != User.Role.ADMIN or not is_active):
            if len(administrators) == 1:
                raise ValidationError("At least one active administrator is required.")
            if target.pk == request.user.pk:
                raise ValidationError("Another administrator must change your access.")
        if target.role == role and target.is_active == is_active:
            return
        target.role = role
        target.is_active = is_active
        update_fields = ["role", "is_active"]
        if role != User.Role.ADMIN and (target.is_staff or target.is_superuser):
            target.is_staff = False
            target.is_superuser = False
            update_fields += ["is_staff", "is_superuser"]
        target.save(update_fields=update_fields)
        if not is_active:
            ActiveSession.objects.filter(user=target).delete()
        record_event(request, "account.access_updated", target=target.pk)
        notify(target, "Account access updated", "An administrator updated your workspace access.")
