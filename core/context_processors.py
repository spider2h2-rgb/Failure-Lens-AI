from urllib.parse import urlsplit

from django.conf import settings
from django.urls import reverse

from core.content import PUBLIC_PAGES
from dashboard.navigation import ADMIN_SECTIONS, USER_MONITORING_SUBLINKS, USER_SECTIONS
from notifications.models import Notification

_MONITORING_GROUP_SLUGS = {slug for slug, _, _ in USER_MONITORING_SUBLINKS if slug != "monitoring"}


def _build_user_sidebar_groups(root, current_path):
    sub_children = [
        {"href": f"{root}{slug}/", "label": lbl, "icon": ico}
        for slug, lbl, ico in USER_MONITORING_SUBLINKS
    ]
    sub_hrefs = {child["href"] for child in sub_children}
    sidebar_groups = []
    for group_name, items in USER_SECTIONS:
        entries = []
        for slug, lbl, ico in items:
            if group_name == "Device Monitoring" and slug in _MONITORING_GROUP_SLUGS:
                continue
            if group_name == "Device Monitoring" and slug == "monitoring":
                entries.append({
                    "kind": "group",
                    "label": "Monitoring",
                    "icon": "activity",
                    "open": current_path in sub_hrefs,
                    "children": sub_children,
                })
                continue
            entries.append({
                "kind": "link",
                "href": f"{root}{slug}/" if slug else root,
                "label": lbl,
                "icon": ico,
            })
        sidebar_groups.append((group_name, entries))
    return sidebar_groups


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
        if not admin:
            context["user_sidebar_groups"] = _build_user_sidebar_groups(root, request.path)
    if user and user.is_authenticated:
        preferences = getattr(user, "preferences", None)
        context["theme"] = preferences.theme if preferences else "system"
        context["unread_notifications"] = Notification.objects.filter(
            recipient=user, read_at__isnull=True
        ).count()
        if not user.is_platform_admin:
            context["recent_notifications"] = list(Notification.objects.filter(recipient=user)[:5])
    return context
