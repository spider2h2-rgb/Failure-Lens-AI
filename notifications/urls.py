from django.urls import path

from .views import index, mark_all_read, mark_read

app_name = "notifications"
urlpatterns = [
    path("", index, name="index"),
    path("read-all/", mark_all_read, name="read_all"),
    path("<int:pk>/read/", mark_read, name="read"),
]
