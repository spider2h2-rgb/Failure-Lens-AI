from django.urls import path

from . import views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.public_page, {"page": "about"}, name="about"),
    path("features/", views.public_page, {"page": "features"}, name="features"),
    path("how-it-works/", views.public_page, {"page": "how"}, name="how"),
    path("architecture/", views.public_page, {"page": "architecture"}, name="architecture"),
    path("documentation/", views.public_page, {"page": "documentation"}, name="documentation"),
    path("contact/", views.contact, name="contact"),
    path("privacy/", views.public_page, {"page": "privacy"}, name="privacy"),
    path("terms/", views.public_page, {"page": "terms"}, name="terms"),
]
