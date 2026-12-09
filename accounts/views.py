from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth import views as auth_views
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from audit.services import record_event
from dashboard.navigation import dashboard_route
from notifications.services import notify

from .forms import LoginForm, PreferencesForm, ProfileForm, RegisterForm, WorkspacePasswordResetForm
from .models import ActiveSession, User, UserPreferences, UserProfile
from .services import DEMO_ACCOUNTS, SESSION_TRACKER, consume_auth_budget, register_browser_session, sign_in


@never_cache
@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect(dashboard_route(request.user))
    demos = DEMO_ACCOUNTS if settings.ENABLE_DEMO_ACCOUNTS else {}
    form = LoginForm(request.POST if request.method == "POST" else None)
    status = 200
    if request.method == "POST":
        demo_role = request.POST.get("demo")
        if demo_role:
            if demo_role not in demos:
                raise Http404
            form = LoginForm({"identifier": demos[demo_role][1], "password": demos[demo_role][2]})
        if form.is_valid():
            identifier = form.cleaned_data["identifier"]
            if not consume_auth_budget(request, identifier):
                form.add_error(None, "Too many sign-in attempts. Try again in 15 minutes.")
                status = 429
            else:
                user = authenticate(request, username=identifier, password=form.cleaned_data["password"])
                if user is not None and (not demo_role or user.role == demo_role):
                    sign_in(request, user, form.cleaned_data["remember"])
                    messages.success(request, f"Welcome, {user.display_name}.")
                    return redirect(dashboard_route(request.user))
                record_event(request, "authentication.failed", "denied")
                form.add_error(None, "Enter a valid email or username and password.")
        if demo_role:
            errors = form.non_field_errors()
            form = LoginForm()
            return render(request, "accounts/login.html", {"form": form, "demos": demos, "demo_errors": errors}, status=status)
    return render(request, "accounts/login.html", {"form": form, "demos": demos}, status=status)


@never_cache
@require_http_methods(["GET", "POST"])
def register_view(request):
    if request.user.is_authenticated:
        return redirect(dashboard_route(request.user))
    form = RegisterForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                UserProfile.objects.create(user=user)
                UserPreferences.objects.create(user=user)
                notify(user, "Welcome to FailureLens AI",
                    "Your workspace is ready. Review your profile and notification preferences.", product=True)
                record_event(request, "account.registered", actor=user)
        except IntegrityError:
            form.add_error(None, "This username or email address is already in use.")
        else:
            sign_in(request, user)
            return redirect(dashboard_route(request.user))
    return render(request, "accounts/register.html", {"form": form})


@login_required
@require_POST
def logout_view(request):
    session_id = request.session.get(SESSION_TRACKER)
    if session_id:
        ActiveSession.objects.filter(user=request.user, pk=session_id).delete()
    record_event(request, "authentication.logout")
    logout(request)
    messages.success(request, "You have been signed out.")
    return redirect("core:home")


@login_required
@require_http_methods(["GET", "POST"])
def profile_view(request):
    user = request.user
    profile, _ = UserProfile.objects.get_or_create(user=user)
    form = ProfileForm(
        request.POST if request.method == "POST" else None, request.FILES or None,
        instance=user, initial={"full_name": user.display_name},
    )
    if request.method == "POST" and form.is_valid():
        new_avatar = form.cleaned_data["avatar"]
        stored_avatar = None
        try:
            with transaction.atomic():
                form.save()
                if new_avatar:
                    profile = UserProfile.objects.select_for_update().get(user=user)
                    old_avatar = profile.avatar
                    profile.avatar = new_avatar
                    profile.save(update_fields=["avatar", "updated_at"])
                    stored_avatar = profile.avatar
                    if old_avatar:
                        transaction.on_commit(lambda: old_avatar.storage.delete(old_avatar.name), robust=True)
                record_event(request, "account.profile_updated")
        except IntegrityError:
            if stored_avatar:
                stored_avatar.delete(save=False)
            form.add_error(None, "This username or email address is already in use.")
        else:
            messages.success(request, "Profile updated.")
            return redirect("accounts:profile")
    return render(request, "accounts/profile.html", {"form": form, "profile": profile})


@login_required
@require_http_methods(["GET"])
def avatar_view(request):
    profile = getattr(request.user, "profile", None)
    if not profile or not profile.avatar:
        raise Http404
    try:
        response = FileResponse(profile.avatar.open("rb"), content_type="image/jpeg")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_http_methods(["GET", "POST"])
def preferences_view(request):
    preferences, _ = UserPreferences.objects.get_or_create(user=request.user)
    form = PreferencesForm(request.POST if request.method == "POST" else None, instance=preferences)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Preferences saved.")
        return redirect("accounts:settings")
    sessions = ActiveSession.objects.filter(user=request.user, expires_at__gt=timezone.now()).order_by("-signed_in_at")
    return render(request, "accounts/settings.html", {
        "form": form,
        "sessions": sessions,
        "current_session": request.session.get(SESSION_TRACKER),
    })


class ChangePasswordView(auth_views.PasswordChangeView):
    template_name = "accounts/change_password.html"
    success_url = reverse_lazy("accounts:profile")

    def form_valid(self, form):
        response = super().form_valid(form)
        ActiveSession.objects.filter(user=self.request.user).delete()
        register_browser_session(self.request, self.request.user)
        record_event(self.request, "account.password_changed")
        messages.success(self.request, "Password changed.")
        return response


class ResetPasswordView(auth_views.PasswordResetView):
    form_class = WorkspacePasswordResetForm
    template_name = "accounts/reset.html"
    email_template_name = "accounts/reset_email.txt"
    subject_template_name = "accounts/reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")

    def form_valid(self, form):
        if consume_auth_budget(self.request, form.cleaned_data["email"], purpose="reset"):
            return super().form_valid(form)
        return redirect(self.success_url)


class ResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "accounts/reset_confirm.html"
    success_url = reverse_lazy("accounts:password_reset_complete")

    def form_valid(self, form):
        response = super().form_valid(form)
        ActiveSession.objects.filter(user=self.user).delete()
        return response
