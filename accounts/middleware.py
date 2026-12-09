from django.contrib.auth import logout
from django.utils import timezone

from .services import SESSION_TRACKER


class ActiveSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        session_id = request.session.get(SESSION_TRACKER)
        if session_id and request.user.is_authenticated:
            if not request.user.active_sessions.filter(pk=session_id, expires_at__gt=timezone.now()).exists():
                logout(request)
        return self.get_response(request)
