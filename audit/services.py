from time import perf_counter

from .models import AuditLog

AUTHENTICATION_STAGES = (
    "User", "Browser", "Django API", "Authentication", "Database", "Role Verification", "Dashboard",
)


def record_event(request, event, status="success", *, actor=None, target=""):
    user = actor if actor is not None else request.user
    return AuditLog.objects.create(
        actor=user if user.is_authenticated else None,
        request_id=request.request_id,
        event=event,
        status=status,
        target=str(target),
        duration_ms=round((perf_counter() - request.started_at) * 1000),
    )

