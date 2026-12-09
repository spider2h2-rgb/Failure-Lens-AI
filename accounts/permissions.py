from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from audit.services import record_event


def role_required(role):
    def decorate(view):
        @login_required
        @wraps(view)
        def checked(request, *args, **kwargs):
            if request.user.role != role:
                record_event(request, "authorization.denied", "denied", target=role)
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return checked

    return decorate

