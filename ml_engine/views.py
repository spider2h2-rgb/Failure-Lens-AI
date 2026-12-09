from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.models import User
from accounts.permissions import role_required
from decision_engine.deployment import approve
from monitoring.services import owned_devices

from .forms import TrainingForm
from .specs import TrainingError
from .training import enqueue, visible_jobs, visible_models


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def train(request, deep=False):
    form = TrainingForm(request.POST if request.method == "POST" else None, user=request.user, deep=deep)
    if request.method == "POST" and form.is_valid():
        values = form.cleaned_data
        try:
            job = enqueue(request.user, values["dataset_version"], algorithm=values["algorithm"], task=values["task"], config=form.config())
        except TrainingError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Training queued. The training worker will process it when resources are available.")
            return redirect("dashboard:training_job", pk=job.pk)
    jobs = visible_jobs(request.user).select_related("dataset_version__dataset")
    jobs = jobs.filter(algorithm="lstm") if deep else jobs.exclude(algorithm="lstm")
    return render(request, "intelligence/train.html", {
        "title": "Deep Learning Training" if deep else "Machine Learning Training", "form": form, "jobs": jobs[:20],
    })


@login_required
@never_cache
def job_detail(request, pk):
    job = get_object_or_404(visible_jobs(request.user), pk=pk)
    return render(request, "intelligence/job.html", {"title": "Training run", "job": job})


@login_required
@never_cache
@require_GET
def job_status(request, pk):
    job = get_object_or_404(visible_jobs(request.user), pk=pk)
    return JsonResponse({"state": job.state, "stage": job.stage, "progress": job.progress})


@login_required
@never_cache
def registry(request, comparison=False):
    page = Paginator(visible_models(request.user), 16).get_page(request.GET.get("page"))
    return render(request, "intelligence/registry.html", {
        "title": "Model Comparison" if comparison else "Model Registry",
        "page_obj": page, "comparison": comparison,
    })


@login_required
@never_cache
def model_detail(request, pk):
    model = get_object_or_404(visible_models(request.user), pk=pk)
    devices = owned_devices(request.user).filter(pk=model.job.dataset_version.dataset.device_id) if model.live_compatible else ()
    from django.db.models import Q
    from decision_engine.models import DeviceIntelligence

    installed = DeviceIntelligence.objects.filter(Q(ml_model=model) | Q(dl_model=model)).select_related("device")
    return render(request, "intelligence/model.html", {
        "title": model.display_name, "model": model, "target_devices": devices,
        "installed": installed.filter(device__owner=request.user),
    })


@login_required
@require_POST
def approve_model(request, pk):
    model = get_object_or_404(visible_models(request.user), pk=pk)
    try:
        approve(request.user, model)
    except TrainingError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Evaluated model approved.")
    return redirect("dashboard:model_detail", pk=pk)


@login_required
@require_POST
def replay(request):
    from uuid import UUID

    from .replay import evaluate

    try:
        available = visible_models(request.user)
        ml = get_object_or_404(available, pk=UUID(request.POST.get("ml", "")))
        dl = get_object_or_404(available, pk=UUID(request.POST.get("dl", "")))
        result = evaluate(ml, dl)
    except (TrainingError, ValueError, ImportError, RuntimeError) as exc:
        messages.error(request, str(exc) if isinstance(exc, TrainingError) else "The selected versions could not be compared.")
        return redirect("dashboard:admin_comparison" if request.user.is_platform_admin else "dashboard:personal_models")
    return render(request, "intelligence/replay.html", {"title": "Architecture Comparison", "result": result})


admin_train = role_required(User.Role.ADMIN)(train)
personal_train = role_required(User.Role.USER)(train)
admin_registry = role_required(User.Role.ADMIN)(registry)
personal_registry = role_required(User.Role.USER)(registry)
