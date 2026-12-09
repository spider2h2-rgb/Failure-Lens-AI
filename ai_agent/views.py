import os

from django import forms
from django.contrib import messages
from django.db.models import Count
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from accounts.models import User
from accounts.permissions import role_required
from monitoring.events import request_event

from .investigation import BUDGET_SECONDS, MAX_TOOLS
from .models import AgentPreferences, Investigation


class PreferencesForm(forms.ModelForm):
    class Meta:
        model = AgentPreferences
        fields = ("enabled", "provider_summary", "cooldown_seconds")
        labels = {"enabled": "Enable evidence investigations", "provider_summary": "Allow optional provider summaries",
                  "cooldown_seconds": "Escalation cooldown (seconds)"}

    def clean_cooldown_seconds(self):
        value = self.cleaned_data["cooldown_seconds"]
        if not 60 <= value <= 3600:
            raise forms.ValidationError("Enter a cooldown of 60 to 3600 seconds.")
        return value


@role_required(User.Role.USER)
@never_cache
@require_http_methods(["GET", "POST"])
def preferences(request):
    prefs = getattr(request.user, "agent_preferences", None) or AgentPreferences(user=request.user)
    form = PreferencesForm(request.POST if request.method == "POST" else None, instance=prefs)
    if request.method == "POST" and form.is_valid():
        form.save()
        request_event(request, "agent.preferences_saved")
        messages.success(request, "Investigation preferences saved.")
        return redirect("dashboard:agent_preferences")
    return render(request, "intelligence/preferences.html", {"title": "AI Agent Investigation", "form": form})


@role_required(User.Role.ADMIN)
@never_cache
def admin_agent(request):
    provider = os.getenv("FAILURELENS_AI_PROVIDER", "").strip() or "Deterministic local report (no LLM configured)"
    model = os.getenv("FAILURELENS_AI_MODEL", "").strip() or "Unavailable"
    status_counts = list(Investigation.objects.values("status").annotate(total=Count("id")).order_by("status"))
    tools = (
        "get_cpu_metrics", "get_cpu_history", "get_memory_metrics", "get_memory_history",
        "get_gpu_metrics", "get_disk_metrics", "get_network_metrics", "get_running_processes",
        "get_top_cpu_processes", "get_top_memory_processes", "get_temperature_history",
        "get_system_logs", "get_application_logs", "get_historical_metrics",
        "get_previous_incidents", "get_device_health", "analyze_metric_correlations",
        "verify_system_recovery",
    )
    return render(request, "intelligence/preferences.html", {
        "title": "AI Agent Configuration",
        "provider_name": provider,
        "provider_model": model,
        "status_counts": status_counts,
        "tools": tools,
        "max_tools": MAX_TOOLS,
        "budget_seconds": BUDGET_SECONDS,
    })
