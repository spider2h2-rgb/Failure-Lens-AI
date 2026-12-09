from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required
from monitoring.services import owned_devices

from .models import ActionProposal, CollectorGrant
from .services import ActionError, decide_action, propose


@role_required(User.Role.USER)
@never_cache
def index(request, mode="all"):
    devices = owned_devices(request.user)
    proposals = ActionProposal.objects.filter(device__in=devices).select_related("device")
    title = "Action Approvals"
    if mode == "pending":
        proposals = proposals.filter(status="proposed")
        title = "Recommended Actions"
    elif mode == "history":
        status_filter = request.GET.get("status", "").strip()
        if status_filter:
            proposals = proposals.filter(status=status_filter)
        title = "Action History"
    page = Paginator(proposals, 18).get_page(request.GET.get("page"))
    return render(request, "intelligence/actions.html", {
        "title": title, "mode": mode, "page_obj": page, "devices": devices,
        "status_filter": request.GET.get("status", "") if mode == "history" else "",
        "grants": CollectorGrant.objects.filter(device__in=devices, last_seen_at__gte=timezone.now() - timedelta(seconds=40)),
    })


@role_required(User.Role.ADMIN)
@never_cache
def aggregate(request):
    groups = ActionProposal.objects.values("status").annotate(total=Count("id")).order_by("status")
    return render(request, "intelligence/aggregate.html", {"title": "Action Approval Center", "groups": groups})


@role_required(User.Role.USER)
@require_POST
def create(request):
    from uuid import UUID

    try:
        device = get_object_or_404(owned_devices(request.user), pk=UUID(request.POST.get("device", "")))
        kind = request.POST.get("kind")
        parameters = {"grant": request.POST.get("grant")}
        if kind == "interval":
            seconds = request.POST.get("seconds", "")
            if not seconds.isdigit() or len(seconds) > 3:
                raise ActionError("Enter a sampling interval from 2 to 300 seconds.")
            parameters = {"seconds": int(seconds)}
        propose(device, kind, parameters)
    except (ActionError, ValueError) as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Action proposed. Review the evidence before approval.")
    return redirect("dashboard:action_approvals")


@role_required(User.Role.USER)
@require_POST
def review(request, pk):
    get_object_or_404(ActionProposal.objects.filter(device__owner=request.user), pk=pk)
    decision = request.POST.get("decision")
    if decision not in {"approve", "reject"}:
        messages.error(request, "Choose approval or rejection.")
    else:
        try:
            decide_action(request.user, pk, approved=decision == "approve")
        except ActionError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Action decision recorded.")
    return redirect("dashboard:action_approvals")
