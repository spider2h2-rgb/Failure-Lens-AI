from urllib.parse import urlsplit

from django.conf import settings
from django.urls import reverse

from core.content import PUBLIC_PAGES
from dashboard.navigation import ADMIN_SECTIONS, USER_SECTIONS
from notifications.models import Notification


def site_context(request):
    github = urlsplit(settings.GITHUB_URL)
    context = {
        "contact_email": settings.CONTACT_EMAIL,
        "github_url": settings.GITHUB_URL if github.scheme == "https" and github.netloc else "",
        "theme": "system",
        "public_links": [(reverse(f"core:{slug}"), label) for slug, label in PUBLIC_PAGES],
    }
    user = getattr(request, "user", None)
    match = request.resolver_match
    workspace_page = match and match.namespace in {"dashboard", "accounts", "notifications"}
    if user and user.is_authenticated and workspace_page:
        admin = user.is_platform_admin
        namespace = "admin" if admin else "user"
        groups = ADMIN_SECTIONS if admin else USER_SECTIONS
        root = reverse(f"dashboard:{namespace}")
        context["workspace_links"] = [
            (name, [(f"{root}{slug}/" if slug else root, label, icon) for slug, label, icon in items])
            for name, items in groups
        ]
    if user and user.is_authenticated:
        preferences = getattr(user, "preferences", None)
        context["theme"] = preferences.theme if preferences else "system"
        context["unread_notifications"] = Notification.objects.filter(
            recipient=user, read_at__isnull=True
        ).count()
    return context
