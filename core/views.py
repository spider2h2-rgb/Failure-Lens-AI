from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .content import COMPONENTS, FAQ, FEATURES, PAGES
from .forms import ContactForm


def home(request):
    return render(request, "core/home.html", {"components": COMPONENTS, "features": FEATURES, "faq": FAQ})


def public_page(request, page):
    return render(request, "core/page.html", {
        "page": PAGES[page], "page_key": page, "components": COMPONENTS, "features": FEATURES,
    })


@require_http_methods(["GET", "POST"])
def contact(request):
    form = ContactForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your message was received.")
        return redirect("core:contact")
    return render(request, "core/contact.html", {"form": form})


def bad_request(request, exception):
    return error_page(request, 400, "Bad request", "The request could not be processed.")


def forbidden(request, exception):
    return error_page(request, 403, "Access denied", "Your account does not have access to this page.")


def not_found(request, exception):
    return error_page(request, 404, "Page not found", "The page may have moved or the address may be incorrect.")


def server_error(request):
    return error_page(request, 500, "Something went wrong", "Try again in a moment.", fallback=True)


def csrf_failure(request, reason=""):
    return error_page(request, 403, "Request verification failed", "Reload the page and submit the form again.")


def error_page(request, status, title, detail, *, fallback=False):
    context = {"status": status, "title": title, "detail": detail}
    return render(None if fallback else request, "core/error.html", context, status=status)
