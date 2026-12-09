from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import Notification


@login_required
@never_cache
def index(request):
    page = Paginator(Notification.objects.filter(recipient=request.user), 15).get_page(request.GET.get("page"))
    return render(request, "notifications/index.html", {"title": "Notifications", "page_obj": page})


@login_required
@require_POST
def mark_read(request, pk):
    selected = get_object_or_404(Notification, pk=pk, recipient=request.user)
    Notification.objects.filter(pk=selected.pk, read_at__isnull=True).update(read_at=timezone.now())
    return redirect("notifications:index")


@login_required
@require_POST
def mark_all_read(request):
    Notification.objects.filter(recipient=request.user, read_at__isnull=True).update(read_at=timezone.now())
    return redirect("notifications:index")
