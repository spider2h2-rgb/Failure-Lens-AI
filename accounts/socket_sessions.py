from django.contrib.auth import HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from .backends import IdentifierBackend
from .models import User
from .services import SESSION_TRACKER


def authorized_socket_user(session_key, user_id):
    if not session_key:
        return None
    session = SessionStore(session_key=session_key).load()
    user = User.objects.filter(pk=user_id).first()
    if user is None or not IdentifierBackend().user_can_authenticate(user):
        return None
    if session.get(SESSION_KEY) != str(user_id):
        return None
    if not constant_time_compare(session.get(HASH_SESSION_KEY, ""), user.get_session_auth_hash()):
        return None
    tracker = session.get(SESSION_TRACKER)
    if tracker and not user.active_sessions.filter(pk=tracker, expires_at__gt=timezone.now()).exists():
        return None
    return user
